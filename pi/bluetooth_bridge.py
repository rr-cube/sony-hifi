#!/usr/bin/env python3
"""Read BlueZ/BlueALSA and bridge the selected Bluetooth stream to MQTT."""

import configparser
import hashlib
import json
import logging
from queue import Empty, Full, Queue
import signal
from threading import Event
from time import monotonic

LOG = logging.getLogger("sony-hifi-bt")
PLAYER_COMMANDS = {
    "play": "Play", "pause": "Pause", "stop": "Stop",
    "nextitem": "Next", "previtem": "Previous",
}
COMMANDS = frozenset(PLAYER_COMMANDS) | {"volumeup", "volumedown"}
POLL_SECONDS = 1.0
CONFIG_PATH = "/etc/sony-hifi-mqtt.conf"


def bluetooth_volume(packed):
    """Decode BlueALSA stereo A2DP levels (7 bits/channel; high bit mute)."""
    return (((packed >> 8) & 127) + (packed & 127)) / 254


def step_volume(packed, step):
    """Change both channel levels by a bounded amount; preserve mute bits."""
    def channel(byte):
        return (byte & 128) | max(0, min(127, (byte & 127) + step))
    return (channel((packed >> 8) & 255) << 8) | channel(packed & 255)


def choose_stream(bluez, bluealsa):
    """Choose one connected incoming A2DP PCM and matching AVRCP player.

    Return public snapshot and private D-Bus paths. Never publish MAC addresses.
    """
    candidates = []
    for path, interfaces in bluealsa.items():
        pcm = interfaces.get("org.bluealsa.PCM1", {})
        if pcm.get("Transport") != "A2DP-sink" or pcm.get("Mode") != "source":
            continue
        device_path = str(pcm.get("Device", ""))
        device_interfaces = bluez.get(device_path, {})
        if not device_interfaces.get("org.bluez.Device1", {}).get("Connected"):
            continue

        preferred = str(device_interfaces.get("org.bluez.MediaControl1", {}).get("Player", ""))
        players = []
        for candidate, candidate_interfaces in bluez.items():
            player = candidate_interfaces.get("org.bluez.MediaPlayer1")
            if player is None:
                continue
            owner = str(player.get("Device", str(candidate).rsplit("/", 1)[0]))
            if owner == device_path:
                players.append((str(candidate), player))
        players.sort(key=lambda item: (
            item[0] == preferred,
            item[1].get("Status") == "playing",
            item[0],
        ), reverse=True)
        player_path, player = players[0] if players else (None, {})
        running = bool(pcm.get("Running", False))
        status = str(player.get("Status", ""))
        if status == "paused":
            state = "paused"
        elif status == "stopped":
            state = "idle"
        elif status in ("playing", "forward-seek", "reverse-seek"):
            state = "playing" if running else "idle"
        else:
            state = "playing" if running else "idle"

        track = player.get("Track", {})
        session_id = hashlib.sha256(f"{device_path}/{pcm.get('Sequence', 0)}/{player_path}".encode()).hexdigest()[:24]
        public = {
            "connected": True,
            "state": state,
            "session_id": session_id,
            "running": running,
            "player_available": player_path is not None,
            "volume_available": "Volume" in pcm,
            "volume": round(bluetooth_volume(int(pcm["Volume"])), 4) if "Volume" in pcm else None,
            "codec": str(pcm.get("Codec", ""))[:64] or None,
            "title": str(track.get("Title", ""))[:1024] or None,
            "artist": str(track.get("Artist", ""))[:1024] or None,
            "album": str(track.get("Album", ""))[:1024] or None,
        }
        priority = (state == "playing", state == "paused", running, int(pcm.get("Sequence", 0)))
        candidates.append((priority, str(path), public, player_path, int(pcm.get("Volume", 0))))

    if not candidates:
        return {"connected": False, "state": "idle"}, None, None, None
    _, pcm_path, public, player_path, packed = max(candidates, key=lambda x: (x[0], x[1]))
    return public, pcm_path, player_path, packed


def parse_command(payload):
    """Accept only a small, addressed, non-shell command object."""
    if len(payload) > 1024:
        return None
    try:
        value = json.loads(payload)
    except (ValueError, UnicodeError):
        return None
    if not isinstance(value, dict):
        return None
    command = value.get("command")
    session_id = value.get("session_id")
    if not isinstance(command, str) or command not in COMMANDS:
        return None
    if not isinstance(session_id, str) or len(session_id) != 24 or any(c not in "0123456789abcdef" for c in session_id):
        return None
    return command, session_id


def main():
    """Run the read-only monitor and validated AVRCP/volume command handler."""
    import dbus
    import paho.mqtt.client as mqtt

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    config = configparser.ConfigParser(interpolation=None)
    config.read(CONFIG_PATH)
    cfg = config["MQTT"]
    base = cfg["base_topic"].rstrip("/") + "/bluetooth/media"
    availability_topic = base + "/availability"
    state_topic = base + "/state"
    command_topic = base + "/set"
    commands = Queue(maxsize=16)
    stop = Event()
    resend = Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{cfg['base_topic']}-bt-media")
    client.username_pw_set(cfg["username"], cfg["password"])
    client.will_set(availability_topic, "offline", qos=1, retain=True)

    def on_connect(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            client.subscribe(command_topic, qos=0)
            resend.set()
        else:
            LOG.warning("MQTT connection rejected: %s", reason)

    def on_message(client, userdata, message):
        if message.topic != command_topic or message.retain:
            return
        command = parse_command(message.payload)
        if command is not None:
            try:
                commands.put_nowait((*command, monotonic()))
            except Full:
                LOG.warning("Command queue full; dropping command")

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(cfg["host"], int(cfg["port"]), 60)
    client.loop_start()
    bus = dbus.SystemBus()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    previous = None
    online = False

    def objects(service, path):
        return dbus.Interface(
            bus.get_object(service, path, introspect=False),
            "org.freedesktop.DBus.ObjectManager",
        ).GetManagedObjects(timeout=3)

    def snapshot():
        return choose_stream(objects("org.bluez", "/"), objects("org.bluealsa", "/org/bluealsa"))

    try:
        while not stop.is_set():
            try:
                # Read before commands so a disconnected/changed sender cannot be controlled.
                public, pcm_path, player_path, packed = snapshot()
                for _ in range(16):
                    try:
                        command, session_id, issued = commands.get_nowait()
                    except Empty:
                        break
                    if (monotonic() - issued > 3 or session_id != public.get("session_id")
                            or not client.is_connected()):
                        continue
                    try:
                        if command in PLAYER_COMMANDS and player_path is not None:
                            remote = dbus.Interface(
                                bus.get_object("org.bluez", player_path, introspect=False),
                                "org.bluez.MediaPlayer1",
                            )
                            getattr(remote, PLAYER_COMMANDS[command])(timeout=3)
                        elif command in ("volumeup", "volumedown") and public["volume_available"] and pcm_path:
                            props = dbus.Interface(
                                bus.get_object("org.bluealsa", pcm_path, introspect=False),
                                "org.freedesktop.DBus.Properties",
                            )
                            current = int(props.Get("org.bluealsa.PCM1", "Volume", timeout=3))
                            props.Set("org.bluealsa.PCM1", "Volume",
                                      dbus.UInt16(step_volume(current, 6 if command == "volumeup" else -6)), timeout=3)
                    except dbus.DBusException as error:
                        LOG.warning("Bluetooth command %s failed: %s", command, error.get_dbus_name())
                    # Refresh for subsequent commands and public state.
                    public, pcm_path, player_path, packed = snapshot()

                if client.is_connected():
                    payload = json.dumps(public, ensure_ascii=False, sort_keys=True)
                    force = resend.is_set()
                    if force:
                        resend.clear()
                    if payload != previous or force or not online:
                        client.publish(state_topic, payload, qos=1, retain=True)
                        previous = payload
                    if force or not online:
                        client.publish(availability_topic, "online", qos=1, retain=True)
                    online = True
                else:
                    online = False
            except dbus.DBusException as error:
                if online or resend.is_set():
                    LOG.warning("Bluetooth D-Bus unavailable: %s", error.get_dbus_name())
                if client.is_connected() and (online or resend.is_set()):
                    client.publish(availability_topic, "offline", qos=1, retain=True)
                    resend.clear()
                online = False
                previous = None
            stop.wait(POLL_SECONDS)
    finally:
        if client.is_connected():
            info = client.publish(availability_topic, "offline", qos=1, retain=True)
            try:
                info.wait_for_publish(timeout=2)
            except RuntimeError:
                pass
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
