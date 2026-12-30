#!/usr/bin/env python3
"""Read BlueZ inventory and manage explicitly selected paired/trusted devices."""
import configparser
import hashlib
import json
import logging
import math
from queue import Empty, Full, Queue
import re
import secrets
import signal
from threading import Event
from time import monotonic, time

LOG = logging.getLogger("sony-hifi-bt-devices")
ADAPTER = "/org/bluez/hci0"
DEVICE_IFACE = "org.bluez.Device1"
ADAPTER_IFACE = "org.bluez.Adapter1"
PROPS = "org.freedesktop.DBus.Properties"
CONFIRM_SECONDS = 20
HEARTBEAT_SECONDS = 15
MAX_DEVICES = 64
COMMANDS = frozenset({"disconnect", "prepare_remove", "confirm_remove", "cancel_remove"})
PATH_PATTERN = re.compile(r"/org/bluez/hci0/dev_(?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2}\Z")
HEX = re.compile(r"[0-9a-f]{24}\Z")


def token():
    return secrets.token_hex(12)


def valid_token(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def countdown(next_elapsed_usec, now):
    if not isinstance(next_elapsed_usec, int) or next_elapsed_usec <= 0:
        return None
    remaining = math.ceil(next_elapsed_usec / 1_000_000 - now)
    # Do not invent a countdown when the timer is missing/wrong.
    return remaining if 0 <= remaining <= 180 else None


def inventory(objects):
    """Return bounded public data and private address mappings for the hci0 adapter."""
    devices = []
    private = {}
    for path, interfaces in objects.items():
        path = str(path)
        if not PATH_PATTERN.fullmatch(path):
            continue
        props = interfaces.get(DEVICE_IFACE)
        if props is None or str(props.get("Adapter", ADAPTER)) != ADAPTER:
            continue
        paired, trusted, connected = (bool(props.get(k, False)) for k in ("Paired", "Trusted", "Connected"))
        if not (paired or trusted or connected):
            continue
        device_id = hashlib.sha256(path.encode()).hexdigest()[:24]
        # Bluetooth aliases can contain arbitrary control characters and can default to an address.
        name = str(props.get("Alias") or props.get("Name") or "").strip()
        name = "".join(c for c in name if c.isprintable())[:80].strip()
        if not name or re.fullmatch(r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}", name):
            name = "Bluetooth device"
        devices.append({"id": device_id, "name": name, "paired": paired,
                        "trusted": trusted, "connected": connected})
        private[device_id] = path
    devices.sort(key=lambda d: (not d["connected"], d["name"].casefold(), d["id"]))
    devices = devices[:MAX_DEVICES]
    return devices, {d["id"]: private[d["id"]] for d in devices}


def parse_command(payload):
    if not isinstance(payload, (str, bytes)) or len(payload) > 1024:
        return None
    try:
        value = json.loads(payload)
    except (ValueError, UnicodeError, RecursionError):
        return None
    if not isinstance(value, dict) or set(value) != {"command", "device_id", "revision", "request_id"}:
        return None
    action = value["command"]
    if not isinstance(action, str) or action not in COMMANDS:
        return None
    if not all(valid_token(value[key]) for key in ("device_id", "revision", "request_id")):
        return None
    return action, value["device_id"], value["revision"], value["request_id"]


class Manager:
    """Bind actions and two-step removal to current inventory and short-lived nonce."""

    def __init__(self):
        self.devices = []
        self.paths = {}
        self.revision = token()
        self.pending = None
        self.pairing = False
        self.remaining = 0

    def reset_commands(self):
        self.revision = token()
        self.pending = None

    def refresh(self, objects, timer_remaining, now):
        devices, paths = inventory(objects)
        if devices != self.devices:
            self.reset_commands()
        self.devices, self.paths = devices, paths
        adapter = objects.get(ADAPTER, {}).get(ADAPTER_IFACE)
        if adapter is None:
            self.reset_commands()
            raise ValueError("Bluetooth adapter not available")
        self.pairing = bool(adapter.get("Pairable") and adapter.get("Discoverable"))
        self.remaining = timer_remaining if self.pairing else 0
        self.expire(now)

    def expire(self, now):
        if self.pending is not None and now >= self.pending[3]:
            self.pending = None

    def public(self, now):
        self.expire(now)
        pending = None
        if self.pending:
            device_id, revision, request_id, deadline = self.pending
            pending = {"device_id": device_id, "request_id": request_id,
                       "remaining": max(0, math.ceil(deadline - now))}
        return {"version": 1, "revision": self.revision, "devices": self.devices,
                "pairing": self.pairing, "pairing_remaining": self.remaining, "pending": pending}

    def command(self, parsed, issued, now, disconnect, remove):
        self.expire(now)
        action, device_id, revision, request_id = parsed
        if now - issued > 3 or now < issued or revision != self.revision:
            return False
        device = next((d for d in self.devices if d["id"] == device_id), None)
        if device is None or device_id not in self.paths:
            return False
        if action == "disconnect":
            if not device["connected"]:
                return False
            self.reset_commands()
            disconnect(self.paths[device_id])
            return True
        if not (device["paired"] or device["trusted"]):
            return False
        if action == "prepare_remove":
            self.pending = (device_id, revision, request_id, now + CONFIRM_SECONDS)
            return True
        if self.pending is None or self.pending[:3] != (device_id, revision, request_id):
            return False
        if action == "cancel_remove":
            self.pending = None
            return True
        if action == "confirm_remove":
            # Consume the nonce before touching BlueZ, even on an error.
            self.reset_commands()
            remove(self.paths[device_id])
            return True
        return False


def main():
    import dbus
    import paho.mqtt.client as mqtt

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = configparser.ConfigParser(interpolation=None)
    parser.read("/etc/sony-hifi-mqtt.conf")
    cfg = parser["MQTT"]
    base = cfg["base_topic"].rstrip("/") + "/bluetooth/devices"
    availability, state_topic, command_topic = (f"{base}/{suffix}" for suffix in ("availability", "state", "set"))
    stop, reconnect = Event(), Event()
    commands = Queue(maxsize=8)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{cfg['base_topic']}-bt-devices")
    client.username_pw_set(cfg["username"], cfg["password"])
    client.will_set(availability, "offline", qos=1, retain=True)

    def on_connect(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            reconnect.set()
            client.subscribe(command_topic, qos=0)
        else:
            LOG.warning("MQTT rejected: %s", reason)

    def on_message(client, userdata, message):
        if message.topic != command_topic or message.retain:
            return
        command = parse_command(message.payload)
        if command is not None:
            try:
                commands.put_nowait((command, monotonic()))
            except Full:
                LOG.warning("Device command queue full")

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(cfg["host"], int(cfg["port"]), 60)
    client.loop_start()
    bus = dbus.SystemBus()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    manager = Manager()
    previous = None
    last_sent = 0
    online = False

    def bluez(path, iface):
        return dbus.Interface(bus.get_object("org.bluez", path, introspect=False), iface)

    def timer_remaining():
        try:
            systemd = dbus.Interface(bus.get_object("org.freedesktop.systemd1", "/org/freedesktop/systemd1"),
                                     "org.freedesktop.systemd1.Manager")
            path = systemd.GetUnit("sony-bt-timeout.timer", timeout=1)
            props = dbus.Interface(bus.get_object("org.freedesktop.systemd1", path, introspect=False), PROPS)
            return countdown(int(props.Get("org.freedesktop.systemd1.Timer",
                                         "NextElapseUSecMonotonic", timeout=1)), monotonic())
        except dbus.DBusException:
            return None

    def read_inventory():
        objects = bluez("/", "org.freedesktop.DBus.ObjectManager").GetManagedObjects(timeout=3)
        adapter = objects.get(ADAPTER, {}).get(ADAPTER_IFACE, {})
        remaining = timer_remaining() if adapter.get("Pairable") and adapter.get("Discoverable") else 0
        manager.refresh(objects, remaining, monotonic())

    def disconnect(path):
        bluez(path, DEVICE_IFACE).Disconnect(timeout=3)

    def remove(path):
        bluez(ADAPTER, ADAPTER_IFACE).RemoveDevice(dbus.ObjectPath(path), timeout=3)

    try:
        while not stop.is_set():
            force = reconnect.is_set()
            if force:
                reconnect.clear()
                manager.reset_commands()
                online = False
            try:
                read_inventory()
                for _ in range(8):
                    try:
                        parsed, issued = commands.get_nowait()
                    except Empty:
                        break
                    if not client.is_connected():
                        continue
                    try:
                        manager.command(parsed, issued, monotonic(), disconnect, remove)
                    except dbus.DBusException as error:
                        LOG.warning("Device command %s failed: %s", parsed[0], error.get_dbus_name())
                    read_inventory()
                if client.is_connected():
                    now = monotonic()
                    public = manager.public(now)
                    if public != previous or force or not online or now - last_sent >= HEARTBEAT_SECONDS:
                        client.publish(state_topic, json.dumps({**public, "timestamp": time()},
                                                              ensure_ascii=False), qos=1, retain=True)
                        # Refresh online as well so late subscribers and reconnects heal.
                        client.publish(availability, "online", qos=1, retain=True)
                        previous, last_sent, online = public, now, True
                else:
                    if online:
                        manager.reset_commands()
                    online = False
            except (dbus.DBusException, ValueError):
                if online or force:
                    LOG.warning("Bluetooth inventory unavailable")
                if client.is_connected() and (online or force):
                    client.publish(availability, "offline", qos=1, retain=True)
                manager.reset_commands()
                previous, online = None, False
            stop.wait(1)
    finally:
        if client.is_connected():
            info = client.publish(availability, "offline", qos=1, retain=True)
            try:
                info.wait_for_publish(timeout=2)
            except RuntimeError:
                pass
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
