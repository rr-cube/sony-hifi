"""Native Home Assistant media player for Sony HiFi streams."""

import json

from homeassistant.components import mqtt
from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .bluetooth import AIRPLAY, BLUETOOTH, BluetoothState, SourceSelector
from .const import CONF_BASE_TOPIC, CONTROLLER_DEVICE_ID, DEFAULT_BASE_TOPIC, DEVICE_NAME, DOMAIN
from .coordinator import AirPlayState

PAUSE_GRACE_SECONDS = 15 * 60
PAUSE_CONFIRMATION_SECONDS = 20

PLAYBACK_FEATURES = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
)
FEATURES = PLAYBACK_FEATURES | MediaPlayerEntityFeature.VOLUME_STEP


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the single media player."""
    async_add_entities([SonyHiFiPlayer(entry)])


class SonyHiFiPlayer(MediaPlayerEntity):
    """Read parsed MQTT metadata and send non-retained remote commands."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry) -> None:
        self._base = entry.data[CONF_BASE_TOPIC]
        self._airplay = f"{self._base}/airplay"
        self._bt_topic = f"{self._base}/bluetooth/media"
        self._attr_unique_id = f"{self._base}_media_player"
        identifiers = {(DOMAIN, self._base)}
        if self._base == DEFAULT_BASE_TOPIC:
            # Attach to the existing MQTT-discovered Pi controller device.
            identifiers.add(("mqtt", CONTROLLER_DEVICE_ID))
        self._attr_device_info = DeviceInfo(
            identifiers=identifiers,
            name=DEVICE_NAME if self._base == DEFAULT_BASE_TOPIC else entry.title,
            manufacturer="Sony",
            model="CMT-GP7",
        )
        self._stream = AirPlayState()
        self._bluetooth = BluetoothState()
        self._bluetooth_online = False
        self._bt_session_seen = False
        self._selection = SourceSelector()
        self._broker_connected = False
        self._controller_online = False
        self._pause_timeout_cancel = None
        self._pause_confirmation_cancel = None

    async def async_added_to_hass(self) -> None:
        """Subscribe to controller availability and raw binary AirPlay messages."""
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_pause_timeout)
        self._broker_connected = mqtt.is_connected(self.hass)
        self.async_on_remove(
            mqtt.async_subscribe_connection_status(self.hass, self._connection_changed)
        )
        self.async_on_remove(
            await mqtt.async_subscribe(
                self.hass, f"{self._base}/availability", self._availability_changed,
                qos=1,
            )
        )
        self.async_on_remove(
            await mqtt.async_subscribe(
                self.hass, f"{self._airplay}/#", self._message_received,
                qos=1, encoding=None,
            )
        )
        self.async_on_remove(
            await mqtt.async_subscribe(
                self.hass, f"{self._bt_topic}/availability",
                self._bluetooth_availability_changed, qos=1,
            )
        )
        self.async_on_remove(
            await mqtt.async_subscribe(
                self.hass, f"{self._bt_topic}/state",
                self._bluetooth_message_received, qos=1,
            )
        )

    @callback
    def _write_state(self) -> None:
        self._selection.update(self._stream, self._bluetooth, self._bluetooth_online)
        self.async_write_ha_state()

    @callback
    def _bluetooth_availability_changed(self, message) -> None:
        self._bluetooth_online = message.payload == "online"
        if not self._bluetooth_online:
            self._bluetooth.clear()
            self._bt_session_seen = False
        self._write_state()

    @callback
    def _bluetooth_message_received(self, message) -> None:
        if isinstance(message.payload, (str, bytes)) and self._bluetooth.update(message.payload):
            self._bt_session_seen |= self._bluetooth.connected
            self._write_state()

    @callback
    def _connection_changed(self, connected: bool) -> None:
        self._broker_connected = connected
        if not connected:
            self._controller_online = False
            self._stream.clear()
            self._bluetooth.clear()
            self._bluetooth_online = False
            self._bt_session_seen = False
            self._selection = SourceSelector()
            self._cancel_pause_timeout()
        self._write_state()

    @callback
    def _availability_changed(self, message) -> None:
        self._controller_online = message.payload == "online"
        if not self._controller_online:
            self._stream.clear()
            self._cancel_pause_timeout()
        self._write_state()

    @callback
    def _message_received(self, message) -> None:
        # Remote commands, raw events and device addresses are ignored by the model.
        field = message.topic.removeprefix(f"{self._airplay}/")
        if isinstance(message.payload, bytes) and self._stream.update(field, message.payload):
            if not self._stream.pause_requested:
                self._cancel_pause_timeout()
            elif not self._stream.pause_pending:
                self._cancel_pause_confirmation()
            self._write_state()

    @callback
    def _cancel_pause_confirmation(self) -> None:
        if self._pause_confirmation_cancel is not None:
            self._pause_confirmation_cancel()
            self._pause_confirmation_cancel = None

    @callback
    def _cancel_pause_timeout(self) -> None:
        self._cancel_pause_confirmation()
        if self._pause_timeout_cancel is not None:
            self._pause_timeout_cancel()
            self._pause_timeout_cancel = None

    @callback
    def _pause_expired(self, _now) -> None:
        self._pause_timeout_cancel = None
        self._cancel_pause_confirmation()
        if self._stream.release_pause():
            self._write_state()

    @callback
    def _pause_confirmation_expired(self, _now) -> None:
        self._pause_confirmation_cancel = None
        if self._stream.pause_pending:
            # No confirming notification: fall back to the last observed state.
            self._cancel_pause_timeout()
            self._stream.release_pause()
            self._write_state()

    @property
    def available(self) -> bool:
        return self._broker_connected and self._controller_online

    @property
    def state(self) -> MediaPlayerState | None:
        state = self._bluetooth.state if self.source == BLUETOOTH else self._stream.state
        if state is None and self.source is None and self._bluetooth_online and self._bt_session_seen:
            return MediaPlayerState.IDLE
        return MediaPlayerState(state) if state is not None else None

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        if not self.available:
            return MediaPlayerEntityFeature(0)
        if self.source == BLUETOOTH:
            features = MediaPlayerEntityFeature(0)
            if self._bluetooth.player_available:
                features |= PLAYBACK_FEATURES
            if self._bluetooth.volume_available:
                features |= MediaPlayerEntityFeature.VOLUME_STEP
            return features
        return FEATURES if self.source == AIRPLAY else MediaPlayerEntityFeature(0)

    @property
    def source(self) -> str | None:
        return self._selection.selected

    @property
    def media_content_type(self) -> MediaType | None:
        return MediaType.MUSIC if self.source is not None else None

    @property
    def media_title(self) -> str | None:
        if self.source == BLUETOOTH:
            return self._bluetooth.title
        return self._stream.title if self.source == AIRPLAY else None

    @property
    def media_artist(self) -> str | None:
        if self.source == BLUETOOTH:
            return self._bluetooth.artist
        return self._stream.artist if self.source == AIRPLAY else None

    @property
    def media_album_name(self) -> str | None:
        if self.source == BLUETOOTH:
            return self._bluetooth.album
        return self._stream.album if self.source == AIRPLAY else None

    @property
    def media_content_id(self) -> str | None:
        return self._stream.track_id if self.source == AIRPLAY else None

    @property
    def volume_level(self) -> float | None:
        if self.source == BLUETOOTH:
            return self._bluetooth.volume
        return self._stream.volume if self.source == AIRPLAY else None

    @property
    def media_image_hash(self) -> str | None:
        return self._stream.cover_hash if self.available and self.source == AIRPLAY else None

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        """Use HA's authenticated media-player proxy; no external image URL."""
        if self.media_image_hash is None:
            return None, None
        return self._stream.cover, self._stream.cover_type

    @property
    def extra_state_attributes(self) -> dict:
        if self.source == BLUETOOTH:
            return {
                "bluetooth_connected": self._bluetooth.connected,
                "bluetooth_transport_running": self._bluetooth.running,
                "bluetooth_codec": self._bluetooth.codec,
            }
        if self.source != AIRPLAY:
            return {}
        return {
            k: v
            for k, v in {
                "airplay_active": self._stream.active,
                "airplay_pause_held": self._stream.held_pause,
                "airplay_pause_pending": self._stream.pause_pending,
                "airplay_client": self._stream.client_name,
                "airplay_stream_type": self._stream.stream_type,
                "genre": self._stream.genre,
            }.items()
            if v is not None
        }

    async def _remote(self, command: str) -> None:
        if not self.available:
            raise HomeAssistantError("Sony HiFi is unavailable")
        if self.source == BLUETOOTH:
            if not self._bluetooth_online or not self._bluetooth.session_id:
                raise HomeAssistantError("No active Bluetooth device")
            if command in ("volumeup", "volumedown"):
                if not self._bluetooth.volume_available:
                    raise HomeAssistantError("Bluetooth volume control unavailable")
            elif not self._bluetooth.player_available:
                raise HomeAssistantError("Bluetooth remote control unavailable")
            await mqtt.async_publish(
                self.hass, f"{self._bt_topic}/set",
                json.dumps({"command": command, "session_id": self._bluetooth.session_id}),
                qos=0, retain=False,
            )
            return
        if self.source != AIRPLAY or not self._stream.session_available:
            raise HomeAssistantError("No active AirPlay session")
        await mqtt.async_publish(
            self.hass, f"{self._airplay}/remote", command, qos=0, retain=False
        )

    async def async_media_play(self) -> None:
        source = self.source
        await self._remote("play")
        if source == AIRPLAY and self._stream.pause_pending:
            # The user resumed before pause was confirmed. Drop the provisional
            # pause and display the last observed (still playing) state.
            self._cancel_pause_timeout()
            self._stream.release_pause()
            self._write_state()

    async def async_media_pause(self) -> None:
        if self.source == BLUETOOTH:
            await self._remote("pause")
            return
        if not self.available or self.source != AIRPLAY or not self._stream.session_available:
            raise HomeAssistantError("No active AirPlay session")
        # Record intent before publishing: playing=0 may arrive while awaiting MQTT.
        self._stream.request_pause()
        self._cancel_pause_timeout()
        self._pause_timeout_cancel = async_call_later(
            self.hass, PAUSE_GRACE_SECONDS, self._pause_expired
        )
        try:
            await self._remote("pause")
        except Exception:
            self._cancel_pause_timeout()
            self._stream.release_pause()
            self._write_state()
            raise

        # Do not delay the UI until buffered AirPlay reports playing=0.
        # If the notification already arrived during publish, no guess is needed.
        if self._stream.mark_pause_sent():
            self._pause_confirmation_cancel = async_call_later(
                self.hass, PAUSE_CONFIRMATION_SECONDS,
                self._pause_confirmation_expired,
            )
            self._write_state()

    async def async_media_stop(self) -> None:
        source = self.source
        await self._remote("stop")
        if source == AIRPLAY:
            self._cancel_pause_timeout()
            if self._stream.release_pause():
                self._write_state()

    async def async_media_next_track(self) -> None:
        await self._remote("nextitem")

    async def async_media_previous_track(self) -> None:
        await self._remote("previtem")

    async def async_volume_up(self) -> None:
        await self._remote("volumeup")

    async def async_volume_down(self) -> None:
        await self._remote("volumedown")
