"""Independent, testable state model for Shairport Sync's parsed MQTT topics."""

from dataclasses import dataclass
from hashlib import sha256
import math

MAX_COVER_BYTES = 5 * 1024 * 1024
MAX_TEXT_BYTES = 8192
TEXT_FIELDS = {"title", "artist", "album", "genre", "track_id", "client_name", "stream_type"}


def normalize_base_topic(value: str) -> str | None:
    """Validate a concrete, non-system MQTT namespace."""
    value = value.strip().strip("/")
    if (
        not value
        or value.startswith("$")
        or len(value.encode("utf-8")) > 512
        or any(c in value for c in ("#", "+", "\x00"))
        or any(not part or not part.isprintable() for part in value.split("/"))
    ):
        return None
    return value


def parse_volume(value: str) -> float | None:
    """Convert the first (AirPlay protocol dB) field to approximate UI volume."""
    try:
        db = float(value.split(",", 1)[0])
    except ValueError:
        return None
    if not math.isfinite(db):
        return None
    return max(0.0, min(1.0, (db + 30.0) / 30.0))


def image_type(data: bytes) -> str | None:
    """Only serve recognized common raster artwork formats."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass
class AirPlayState:
    """Current stream, not the physical power state of the original amplifier."""

    active: bool | None = None
    playing: bool | None = None
    pause_requested: bool = False
    pause_pending: bool = False
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    genre: str | None = None
    track_id: str | None = None
    client_name: str | None = None
    stream_type: str | None = None
    volume: float | None = None
    cover: bytes | None = None
    cover_type: str | None = None
    cover_hash: str | None = None

    @property
    def state(self) -> str | None:
        """Return HA's state value; unknown until a meaningful MQTT event arrives."""
        if self.pause_pending:
            return "paused"
        if self.playing is True:
            return "playing"
        if self.held_pause:
            return "paused"
        if self.active is True:
            return "paused" if self.playing is False else "idle"
        if self.active is False:
            return "idle"
        return None

    @property
    def session_available(self) -> bool:
        """Whether the sender can plausibly accept remote commands."""
        return self.active is True or self.playing is True or self.held_pause

    @property
    def held_pause(self) -> bool:
        """A locally requested pause that has stopped producing audio."""
        return self.pause_requested and self.playing is False

    def request_pause(self) -> None:
        """Remember a pause command before receiving its MQTT response."""
        self.pause_requested = True

    def mark_pause_sent(self) -> bool:
        """Show pause immediately after MQTT accepts the command, provisionally."""
        if not self.pause_requested or self.playing is not True:
            return False
        self.pause_pending = True
        return True

    def release_pause(self) -> bool:
        """End the pause grace period, clearing an inactive session."""
        if not self.pause_requested:
            return False
        self.pause_requested = False
        self.pause_pending = False
        if self.active is False and self.playing is not True:
            self.clear()
            self.active = self.playing = False
        return True

    def clear(self) -> None:
        """Discard previously observed playback state."""
        self.__dict__.update(AirPlayState().__dict__)

    def update(self, topic: str, payload: bytes) -> bool:
        """Apply one observed topic and signal whether entity state changed."""
        if topic == "cover":
            if not payload or payload == b"--":
                changed = self.cover is not None
                self.cover = self.cover_type = self.cover_hash = None
                return changed
            if len(payload) > MAX_COVER_BYTES or not (mime := image_type(payload)):
                return False
            if payload == self.cover:
                return False
            self.cover = payload
            self.cover_type = mime
            self.cover_hash = sha256(payload).hexdigest()[:16]
            return True

        if topic not in TEXT_FIELDS | {"active", "playing", "volume"}:
            return False
        if len(payload) > MAX_TEXT_BYTES:
            return False
        try:
            value = payload.decode("utf-8").strip()
        except UnicodeDecodeError:
            return False

        if topic == "active":
            if value not in ("0", "1"):
                return False
            if value == "0":
                # Shairport's active flag measures recent audio activity, not
                # RTSP connection lifetime. An explicit local pause can still
                # be resumed even after active_end.
                if self.pause_requested:
                    changed = self.active is not False or self.playing is not False or self.pause_pending
                    self.active = self.playing = False
                    self.pause_pending = False
                    return changed
                if self.active is False and self.playing is False and self.cover is None and self.title is None:
                    return False
                self.clear()
                self.active = self.playing = False
                return True
            return self._assign("active", True)

        if topic == "playing":
            if value not in ("0", "1"):
                return False
            was_pending = self.pause_pending
            if value == "0":
                # A stop-playing notification confirms the provisional pause.
                self.pause_pending = False
            elif self.playing is not True:
                # A confirmed transition back to playback ends the pause hold.
                self.pause_requested = False
                self.pause_pending = False
            changed = self._assign("playing", value == "1")
            return changed or was_pending != self.pause_pending

        if topic == "volume":
            return self._assign("volume", parse_volume(value))

        return self._assign(topic, value if value and value != "--" else None)

    def _assign(self, key: str, value: object) -> bool:
        if getattr(self, key) == value:
            return False
        setattr(self, key, value)
        return True
