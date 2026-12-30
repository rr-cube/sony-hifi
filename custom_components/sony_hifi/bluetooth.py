"""Bluetooth bridge protocol and deterministic source selection."""

from dataclasses import dataclass
import json
import math

AIRPLAY = "AirPlay 2"
BLUETOOTH = "Bluetooth"


@dataclass
class BluetoothState:
    """Snapshot from the Pi; invalid messages never mutate current state."""
    connected: bool = False
    state: str = "idle"
    session_id: str | None = None
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    codec: str | None = None
    volume: float | None = None
    running: bool = False
    player_available: bool = False
    volume_available: bool = False

    def clear(self) -> None:
        self.__dict__.update(BluetoothState().__dict__)

    def update(self, payload: str | bytes) -> bool:
        if len(payload) > 16384:
            return False
        try:
            value = json.loads(payload)
        except (ValueError, UnicodeError):
            return False
        if not isinstance(value, dict) or type(value.get("connected")) is not bool:
            return False
        if not value["connected"]:
            new = BluetoothState()
        else:
            state = value.get("state")
            token = value.get("session_id")
            if state not in ("idle", "paused", "playing") or not isinstance(token, str):
                return False
            if len(token) != 24 or any(c not in "0123456789abcdef" for c in token):
                return False

            def text(key):
                val = value.get(key)
                return val[:1024] if isinstance(val, str) and val else None

            volume = value.get("volume")
            if type(volume) not in (int, float) or not 0 <= volume <= 1 or not math.isfinite(volume):
                volume = None
            new = BluetoothState(
                connected=True, state=state, session_id=token,
                title=text("title"), artist=text("artist"), album=text("album"),
                codec=text("codec"), volume=volume, running=value.get("running") is True,
                player_available=value.get("player_available") is True,
                volume_available=value.get("volume_available") is True and volume is not None,
            )
        if new == self:
            return False
        self.__dict__.update(new.__dict__)
        return True


class SourceSelector:
    """Select the most recently started playing source, otherwise retain a paused one.

    This chooses the displayed/controlled source; it does not arbitrate PCM hardware.
    """

    def __init__(self) -> None:
        self.selected = None
        self._previous = {AIRPLAY: None, BLUETOOTH: None}

    def update(self, airplay, bluetooth, bluetooth_online: bool) -> str | None:
        states = {
            AIRPLAY: airplay.state if airplay.session_available else None,
            BLUETOOTH: bluetooth.state if bluetooth_online and bluetooth.connected else None,
        }
        newly_playing = [
            source for source, state in states.items()
            if state == "playing" and self._previous[source] != "playing"
        ]
        if newly_playing:
            self.selected = newly_playing[-1]
        else:
            for preferred in ("playing", "paused", "idle"):
                matches = [source for source, state in states.items() if state == preferred]
                if matches:
                    if self.selected not in matches:
                        self.selected = matches[0]
                    break
            else:
                self.selected = None
        self._previous = states
        return self.selected
