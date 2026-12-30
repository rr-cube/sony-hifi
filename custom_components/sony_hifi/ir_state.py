"""Small, bounded IR bridge status protocol shared by entity handlers."""
import json
import math
import re
from dataclasses import dataclass

ACTIONS = ("power_toggle", "volume_up", "volume_down", "mute", "function",
           "md", "cd", "tape", "tuner", "play", "pause", "stop", "next", "previous")
MAX_AGE = 45
TOKEN = re.compile(r"[0-9a-f]{24}\Z")

@dataclass(frozen=True)
class Snapshot:
    timestamp: float
    session: str
    actions: tuple[str, ...]

def parse_snapshot(payload, now):
    if not isinstance(payload, (str, bytes)) or len(payload) > 2048:
        return None
    try:
        data = json.loads(payload)
        if not isinstance(data, dict) or set(data) != {"version", "timestamp", "session", "actions"}:
            return None
        if type(data["version"]) is not int or data["version"] != 1:
            return None
        timestamp = data["timestamp"]
        if type(timestamp) not in (int, float) or not math.isfinite(timestamp) or not -15 <= now - timestamp < MAX_AGE:
            return None
        if not isinstance(data["session"], str) or not TOKEN.fullmatch(data["session"]):
            return None
        actions = data["actions"]
        if not isinstance(actions, list) or len(actions) > len(ACTIONS) or not all(isinstance(a, str) and a in ACTIONS for a in actions) or len(set(actions)) != len(actions):
            return None
        return Snapshot(float(timestamp), data["session"], tuple(actions))
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return None
