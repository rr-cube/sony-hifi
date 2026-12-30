#!/usr/bin/env python3
"""Controller for fresh installations, compatible with the legacy MQTT contract."""
import configparser
import hashlib
import json
import logging
from queue import Empty, Full, Queue
import signal
import subprocess
from threading import Event
from time import monotonic

LOG = logging.getLogger("sony-hifi-controller")


def main():
    import dbus
    import paho.mqtt.client as mqtt

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    config = configparser.ConfigParser(interpolation=None)
    config.read("/etc/sony-hifi-mqtt.conf")
    cfg = config["MQTT"]
    base = cfg["base_topic"].rstrip("/")
    discovery_prefix = cfg["discovery_prefix"].rstrip("/")
    identifier = "sony_gp7" if base == "sony-hifi" else "sony_gp7_" + hashlib.sha256(base.encode()).hexdigest()[:12]
    device = {
        "identifiers": ["sony_cmt_gp7" if base == "sony-hifi" else identifier],
        "name": "Sony CMT-GP7", "manufacturer": "Sony", "model": "CMT-GP7",
    }
    availability = f"{base}/availability"
    command_topic = f"{base}/bluetooth/pairing/set"
    stop = Event()
    wake = Event()
    queue = Queue(maxsize=8)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{base}-controller")
    client.username_pw_set(cfg["username"], cfg["password"])
    client.will_set(availability, "offline", qos=1, retain=True)

    def publish(topic, value):
        client.publish(f"{base}/{topic}", value, qos=1, retain=True)

    def discovery(component, key, name, **options):
        payload = {
            "name": name, "unique_id": f"{identifier}_{key}", "device": device,
            "availability_topic": availability, **options,
        }
        client.publish(f"{discovery_prefix}/{component}/{identifier}/{key}/config",
                       json.dumps(payload), qos=1, retain=True)

    def on_connect(client, userdata, flags, reason, properties):
        if reason.is_failure:
            LOG.warning("MQTT rejected: %s", reason)
            return
        discovery("switch", "pairing", "Bluetooth-Kopplungsmodus",
                  state_topic=f"{base}/bluetooth/pairing", command_topic=command_topic,
                  icon="mdi:bluetooth", retain=False)
        discovery("sensor", "bt_connected", "Bluetooth-Geräte",
                  state_topic=f"{base}/bluetooth/connected", icon="mdi:bluetooth-connect")
        client.subscribe(command_topic, qos=0)
        publish("availability", "online")
        wake.set()
        LOG.info("MQTT connected")

    def on_message(client, userdata, message):
        if message.topic != command_topic or message.retain or message.payload not in (b"ON", b"OFF"):
            return
        try:
            queue.put_nowait((message.payload, monotonic()))
            wake.set()
        except Full:
            LOG.warning("Pairing command queue full")

    def shutdown(*_):
        stop.set()
        wake.set()

    def update_status():
        bus = dbus.SystemBus()
        adapter = dbus.Interface(bus.get_object("org.bluez", "/org/bluez/hci0"),
                                 "org.freedesktop.DBus.Properties")
        pairable = adapter.Get("org.bluez.Adapter1", "Pairable", timeout=3)
        discoverable = adapter.Get("org.bluez.Adapter1", "Discoverable", timeout=3)
        publish("bluetooth/pairing", "ON" if pairable and discoverable else "OFF")
        manager = dbus.Interface(bus.get_object("org.bluez", "/"),
                                 "org.freedesktop.DBus.ObjectManager")
        connected = sum(1 for interfaces in manager.GetManagedObjects(timeout=3).values()
                        if interfaces.get("org.bluez.Device1", {}).get("Connected", False))
        publish("bluetooth/connected", str(connected))

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(cfg["host"], int(cfg["port"]), 60)
    client.loop_start()
    try:
        while not stop.is_set():
            wake.clear()
            while not stop.is_set():
                try:
                    command, arrival = queue.get_nowait()
                except Empty:
                    break
                if client.is_connected() and monotonic() - arrival <= 5:
                    try:
                        subprocess.run(["/usr/local/bin/sony-bt", "pair" if command == b"ON" else "stop"],
                                       check=True, timeout=15)
                    except (OSError, subprocess.SubprocessError):
                        LOG.warning("Pairing command failed")
            if client.is_connected():
                try:
                    update_status()
                except dbus.DBusException:
                    LOG.warning("Bluetooth status unavailable")
            wake.wait(3)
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
