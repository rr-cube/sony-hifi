"""Validate the public BlueZ inventory protocol independently of Home Assistant."""
from dataclasses import dataclass
import json
import math
import re

MAX_AGE = 45
TOKEN = re.compile(r"[0-9a-f]{24}\Z")

def valid_token(value):
    return isinstance(value, str) and TOKEN.fullmatch(value) is not None

@dataclass(frozen=True)
class Snapshot:
    timestamp: float
    revision: str
    devices: tuple
    pairing: bool
    pairing_remaining: int | None
    pending: dict | None

    def labels(self):
        # Keep unique names readable and disambiguate duplicate aliases.
        names = [d["name"] for d in self.devices]
        labels = {d["name"] if names.count(d["name"]) == 1 else f"{d['name']} · {d['id'][:6]}": d["id"]
                  for d in self.devices}
        if len(labels) != len(self.devices):
            return {f"{d['name']} · {d['id']}": d["id"] for d in self.devices}
        return labels

def parse_snapshot(payload, now):
    if not isinstance(payload, (str, bytes)) or len(payload) > 65536:
        return None
    try:
        data = json.loads(payload)
        if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
            return None
        timestamp = data["timestamp"]
        if type(timestamp) not in (int, float) or not math.isfinite(timestamp) or not -15 <= now - timestamp < MAX_AGE:
            return None
        if not valid_token(data["revision"]) or type(data["pairing"]) is not bool:
            return None
        remaining = data["pairing_remaining"]
        if remaining is not None and (type(remaining) is not int or not 0 <= remaining <= 180):
            return None
        if not data["pairing"] and remaining != 0:
            return None
        devices = data["devices"]
        if not isinstance(devices, list) or len(devices) > 64:
            return None
        seen = set()
        for d in devices:
            if not isinstance(d, dict) or set(d) != {"id", "name", "paired", "trusted", "connected"}:
                return None
            if not valid_token(d["id"]) or d["id"] in seen:
                return None
            seen.add(d["id"])
            if not isinstance(d["name"], str) or not 1 <= len(d["name"]) <= 80 or not d["name"].isprintable():
                return None
            if not all(type(d[k]) is bool for k in ("paired", "trusted", "connected")) or not any(d[k] for k in ("paired", "trusted", "connected")):
                return None
        pending = data["pending"]
        if pending is not None:
            if not isinstance(pending, dict) or set(pending) != {"device_id", "request_id", "remaining"}:
                return None
            if not valid_token(pending["request_id"]) or not valid_token(pending["device_id"]):
                return None
            if type(pending["remaining"]) is not int or not 1 <= pending["remaining"] <= 20:
                return None
            if not any(d["id"] == pending["device_id"] and (d["paired"] or d["trusted"]) for d in devices):
                return None
        return Snapshot(float(timestamp), data["revision"], tuple(devices), data["pairing"], remaining, pending)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return None
