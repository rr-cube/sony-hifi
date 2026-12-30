#!/usr/bin/env python3
"""Read-only Pi diagnostics for the Sony HiFi integration."""
import configparser
import json
import logging
import math
from pathlib import Path
import re
import shutil
import signal
import subprocess
from threading import Event
from time import time

CONFIG_PATH = "/etc/sony-hifi-mqtt.conf"
INTERVAL = 30
SERVICES = (
    "shairport-sync", "nqptp", "bluealsa", "sony-bluetooth",
    "sony-bluetooth-agent", "sony-hifi-controller", "sony-hifi-bt-bridge",
)
SERVICE_STATES = {
    "active", "inactive", "failed", "activating", "deactivating",
    "reloading", "maintenance", "refreshing", "not-found",
}
LOG = logging.getLogger("sony-hifi-diagnostics")


def read_number(path, scale=1):
    try:
        value = float(Path(path).read_text().split()[0]) / scale
        return value if math.isfinite(value) else None
    except (OSError, ValueError, IndexError):
        return None


def memory_percent(text):
    """Use MemAvailable rather than counting reclaimable cache as used."""
    fields = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key in ("MemTotal", "MemAvailable"):
            try:
                fields[key] = int(value.split()[0])
            except (ValueError, IndexError):
                return None
    total, available = fields.get("MemTotal", 0), fields.get("MemAvailable", -1)
    if total > 0 and 0 <= available <= total:
        return round(100 * (total - available) / total, 1)
    return None


def wifi_signal(text):
    match = re.search(r"^\s*signal:\s*(-?\d+)\s*dBm\s*$", text, re.MULTILINE)
    if match:
        value = int(match.group(1))
        if -150 <= value <= 0:
            return value
    return None


def service_states(text):
    result = dict.fromkeys(SERVICES, "unknown")
    for block in re.split(r"\n\s*\n", text.strip()):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        name = fields.get("Id", "").removesuffix(".service")
        state = "not-found" if fields.get("LoadState") == "not-found" else fields.get("ActiveState")
        if name in result and state in SERVICE_STATES:
            result[name] = state
    return result


def command_output(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=5, check=False)
        return result.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def collect():
    try:
        memory = memory_percent(Path("/proc/meminfo").read_text())
    except OSError:
        memory = None
    try:
        disk = shutil.disk_usage("/")
        disk_percent = round(100 * disk.used / disk.total, 1) if disk.total else None
    except OSError:
        disk_percent = None
    return {
        "version": 1,
        "timestamp": time(),
        "temperature": read_number("/sys/class/thermal/thermal_zone0/temp", 1000),
        "uptime": read_number("/proc/uptime"),
        "wifi_signal": wifi_signal(command_output("/usr/sbin/iw", "dev", "wlan0", "link")),
        "memory_percent": memory,
        "disk_percent": disk_percent,
        "services": service_states(command_output(
            "/usr/bin/systemctl", "show", "--no-pager", "--property=Id,LoadState,ActiveState",
            *(f"{name}.service" for name in SERVICES)
        )),
    }


def main():
    import paho.mqtt.client as mqtt

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(CONFIG_PATH)
    cfg = parser["MQTT"]
    base = cfg["base_topic"].rstrip("/")
    state_topic = f"{base}/diagnostics/state"
    availability_topic = f"{base}/diagnostics/availability"
    stop = Event()
    wake = Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{base}-diagnostics")
    client.username_pw_set(cfg["username"], cfg["password"])
    client.will_set(availability_topic, "offline", qos=1, retain=True)

    def connected(client, userdata, flags, reason, properties):
        if reason.is_failure:
            LOG.warning("MQTT connection rejected: %s", reason)
        else:
            LOG.info("Diagnostics MQTT connected")
            wake.set()

    def shutdown(*_):
        stop.set()
        wake.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    client.on_connect = connected
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(cfg["host"], int(cfg["port"]), 60)
    client.loop_start()
    try:
        while not stop.is_set():
            wake.clear()
            if client.is_connected():
                snapshot = collect()
                client.publish(state_topic, json.dumps(snapshot, allow_nan=False), qos=1, retain=True)
                client.publish(availability_topic, "online", qos=1, retain=True)
            wake.wait(INTERVAL)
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
