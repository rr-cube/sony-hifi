"""Validate the read-only diagnostics snapshot and reject stale readings."""
from dataclasses import dataclass
import json
import math

MAX_AGE = 90
SERVICES = (
    "shairport-sync", "nqptp", "bluealsa", "sony-bluetooth",
    "sony-bluetooth-agent", "sony-hifi-controller", "sony-hifi-bt-bridge",
)
SERVICE_STATES = frozenset({
    "active", "inactive", "failed", "activating", "deactivating",
    "reloading", "maintenance", "refreshing", "not-found", "unknown",
})
RANGES = {
    "temperature": (-40, 150),
    "uptime": (0, 3155760000),
    "wifi_signal": (-150, 0),
    "memory_percent": (0, 100),
    "disk_percent": (0, 100),
}


def number(value, lower, upper):
    if type(value) not in (int, float) or not lower <= value <= upper:
        return None
    return value if math.isfinite(value) else None


@dataclass(frozen=True)
class Snapshot:
    timestamp: float
    values: dict
    services: dict

    @property
    def active_services(self):
        if "unknown" in self.services.values():
            return None
        return sum(state == "active" for state in self.services.values())


def parse_snapshot(payload, now):
    if not isinstance(payload, (str, bytes)) or len(payload) > 16384:
        return None
    try:
        value = json.loads(payload)
    except (ValueError, UnicodeError, RecursionError):
        return None
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1:
        return None
    timestamp = number(value.get("timestamp"), now - MAX_AGE, now + 15)
    if timestamp is None:
        return None
    metrics = {key: number(value.get(key), *bounds) for key, bounds in RANGES.items()}
    raw_services = value.get("services")
    raw_services = raw_services if isinstance(raw_services, dict) else {}
    services = {}
    for name in SERVICES:
        state = raw_services.get(name)
        services[name] = state if isinstance(state, str) and state in SERVICE_STATES else "unknown"
    return Snapshot(timestamp, metrics, services)
