"""Contract tests with mocked Home Assistant MQTT and timer interfaces."""
import importlib
import json
from enum import IntFlag, StrEnum
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, call, patch


class Feature(IntFlag):
    PLAY = 1
    PAUSE = 2
    STOP = 4
    NEXT_TRACK = 8
    PREVIOUS_TRACK = 16
    VOLUME_STEP = 32


class State(StrEnum):
    PLAYING = "playing"
    PAUSED = "paused"
    IDLE = "idle"


class MediaType(StrEnum):
    MUSIC = "music"


class Entity:
    def async_write_ha_state(self):
        pass


class HomeAssistantError(Exception):
    pass


def module(name, **attrs):
    result = ModuleType(name)
    result.__dict__.update(attrs)
    return result


class MediaPlayerTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.mqtt = module("homeassistant.components.mqtt", async_publish=AsyncMock())
        cls.schedule = Mock()
        cls.cancel_timer = Mock()
        cls.cancel_confirmation = Mock()
        cls.schedule.side_effect = lambda _hass, delay, _cb: (
            cls.cancel_confirmation if delay == 20 else cls.cancel_timer
        )
        package = module("sony_hifi_adapter_test")
        package.__path__ = [
            str(Path(__file__).parents[1] / "custom_components" / "sony_hifi")
        ]
        modules = {
            "sony_hifi_adapter_test": package,
            "homeassistant": module("homeassistant"),
            "homeassistant.components": module("homeassistant.components", mqtt=cls.mqtt),
            "homeassistant.components.mqtt": cls.mqtt,
            "homeassistant.components.media_player": module(
                "homeassistant.components.media_player",
                MediaPlayerDeviceClass=SimpleNamespace(SPEAKER="speaker"),
                MediaPlayerEntity=Entity,
                MediaPlayerEntityFeature=Feature,
                MediaPlayerState=State,
                MediaType=MediaType,
            ),
            "homeassistant.config_entries": module("homeassistant.config_entries", ConfigEntry=object),
            "homeassistant.core": module("homeassistant.core", HomeAssistant=object, callback=lambda fn: fn),
            "homeassistant.exceptions": module("homeassistant.exceptions", HomeAssistantError=HomeAssistantError),
            "homeassistant.helpers": module("homeassistant.helpers"),
            "homeassistant.helpers.device_registry": module("homeassistant.helpers.device_registry", DeviceInfo=dict),
            "homeassistant.helpers.entity_platform": module("homeassistant.helpers.entity_platform", AddEntitiesCallback=object),
            "homeassistant.helpers.event": module("homeassistant.helpers.event", async_call_later=cls.schedule),
        }
        cls.module_patch = patch.dict(sys.modules, modules)
        cls.module_patch.start()
        cls.addClassCleanup(cls.module_patch.stop)
        cls.adapter = importlib.import_module("sony_hifi_adapter_test.media_player")

    async def asyncSetUp(self):
        self.mqtt.async_publish.reset_mock(side_effect=True, return_value=True)
        self.schedule.reset_mock()
        self.cancel_timer.reset_mock()
        self.cancel_confirmation.reset_mock()
        self.player = self.adapter.SonyHiFiPlayer(
            SimpleNamespace(data={"base_topic": "sony-hifi"}, title="Sony HiFi")
        )
        self.player.hass = object()
        self.player._broker_connected = self.player._controller_online = True
        self.send("active", b"1")
        self.send("playing", b"1")
        self.send("title", b"Test track")
        self.send("cover", b"\xff\xd8\xfftest")

    def send(self, field, payload):
        self.player._message_received(
            SimpleNamespace(topic=f"sony-hifi/airplay/{field}", payload=payload)
        )

    def send_bluetooth(self, state, **kwargs):
        self.player._bluetooth_message_received(SimpleNamespace(payload=json.dumps({
            "connected": True, "session_id": "a"*24, "state": state,
            "title": "BT track", "artist": "BT artist",
            "album": "BT album", "volume": 0.3,
            "player_available": True, "volume_available": True, **kwargs
        })))

    async def test_bluetooth_commands_and_metadata(self):
        self.player._bluetooth_availability_changed(SimpleNamespace(payload="online"))
        self.send_bluetooth("playing")
        self.assertEqual(self.player.source, "Bluetooth")
        self.assertEqual(self.player.state, State.PLAYING)
        self.assertEqual(self.player.media_title, "BT track")
        self.assertEqual(self.player.media_artist, "BT artist")
        self.assertEqual(self.player.media_album_name, "BT album")
        self.assertIsNone(self.player.media_image_hash)
        await self.player.async_media_pause()
        self.mqtt.async_publish.assert_awaited_with(
            self.player.hass, "sony-hifi/bluetooth/media/set",
            json.dumps({"command": "pause", "session_id": "a"*24}), qos=0, retain=False
        )
        self.assertFalse(self.player._stream.pause_requested)
        # Simulate AirPlay ending during Bluetooth play, then AVRCP pause.
        self.send("active", b"0")
        self.send_bluetooth("paused", running=True)
        self.assertEqual(self.player.source, "Bluetooth")
        self.assertEqual(self.player.state, State.PAUSED)
        await self.player.async_volume_up()
        self.mqtt.async_publish.assert_awaited_with(
            self.player.hass, "sony-hifi/bluetooth/media/set",
            json.dumps({"command": "volumeup", "session_id": "a"*24}), qos=0, retain=False
        )
        self.player._bluetooth_message_received(SimpleNamespace(
            payload='{"connected": false, "state":"idle"}'
        ))
        self.assertEqual(self.player.state, State.IDLE)
        self.assertIsNone(self.player.source)

    async def test_bluetooth_disconnect_without_airplay_observations(self):
        self.player._stream.clear()
        self.player._bluetooth_availability_changed(SimpleNamespace(payload="online"))
        self.send_bluetooth("playing")
        self.player._bluetooth_message_received(SimpleNamespace(
            payload='{"connected": false, "state":"idle"}'
        ))
        self.assertEqual(self.player.state, State.IDLE)
        self.assertIsNone(self.player.source)

    async def test_bluetooth_bridge_offline_falls_back_to_airplay(self):
        self.player._bluetooth_availability_changed(SimpleNamespace(payload="online"))
        self.send_bluetooth("playing")
        self.player._bluetooth_availability_changed(SimpleNamespace(payload="offline"))
        self.assertEqual(self.player.source, "AirPlay 2")
        self.assertEqual(self.player.media_title, "Test track")
        self.assertIsNotNone(self.player.media_image_hash)

    async def test_bluetooth_player_feature_capability(self):
        self.player._bluetooth_availability_changed(SimpleNamespace(payload="online"))
        self.send_bluetooth("playing", player_available=False)
        self.assertEqual(self.player.supported_features, Feature.VOLUME_STEP)
        with self.assertRaises(HomeAssistantError):
            await self.player.async_media_pause()

    async def simulate_pause(self):
        await self.player.async_media_pause()
        self.send("playing", b"0")
        self.send("active", b"0")

    async def test_pause_resume_after_inactive(self):
        await self.simulate_pause()
        self.assertEqual(self.player.state, State.PAUSED)
        self.assertTrue(self.player.supported_features & Feature.PLAY)
        self.assertEqual(self.player.media_title, "Test track")
        self.assertEqual(await self.player.async_get_media_image(), (b"\xff\xd8\xfftest", "image/jpeg"))
        self.schedule.assert_has_calls([
            call(self.player.hass, 900, self.player._pause_expired),
            call(self.player.hass, 20, self.player._pause_confirmation_expired),
        ])
        self.cancel_confirmation.assert_called_once()
        await self.player.async_media_play()
        self.mqtt.async_publish.assert_awaited_with(
            self.player.hass, "sony-hifi/airplay/remote", "play", qos=0, retain=False
        )
        self.send("playing", b"1")
        self.assertEqual(self.player.state, State.PLAYING)
        self.cancel_timer.assert_called_once()
        self.send("active", b"0")
        self.assertEqual(self.player.state, State.IDLE)
        self.assertEqual(self.player.supported_features, Feature(0))

    async def test_immediate_pause_display_before_feedback(self):
        await self.player.async_media_pause()
        self.assertEqual(self.player.state, State.PAUSED)
        self.assertTrue(self.player._stream.playing)
        self.assertTrue(self.player.extra_state_attributes["airplay_pause_pending"])
        self.assertTrue(self.player.supported_features & Feature.PLAY)
        self.send("playing", b"0")
        self.assertFalse(self.player.extra_state_attributes["airplay_pause_pending"])
        self.assertEqual(self.player.state, State.PAUSED)
        self.cancel_confirmation.assert_called_once()

    async def test_missing_confirmation_reverts_to_observed_playing(self):
        await self.player.async_media_pause()
        self.player._pause_confirmation_expired(None)
        self.assertEqual(self.player.state, State.PLAYING)
        self.assertFalse(self.player._stream.pause_requested)
        self.cancel_timer.assert_called_once()

    async def test_immediate_resume_supersedes_provisional_pause(self):
        await self.player.async_media_pause()
        await self.player.async_media_play()
        self.assertEqual(self.player.state, State.PLAYING)
        self.assertFalse(self.player._stream.pause_requested)
        self.cancel_confirmation.assert_called_once()
        self.cancel_timer.assert_called_once()

    async def test_confirmation_during_mqtt_publication(self):
        async def confirm(*_args, **_kwargs):
            self.send("playing", b"0")
        self.mqtt.async_publish.side_effect = confirm
        await self.player.async_media_pause()
        self.assertEqual(self.player.state, State.PAUSED)
        self.assertFalse(self.player._stream.pause_pending)
        self.schedule.assert_called_once_with(self.player.hass, 900, self.player._pause_expired)

    async def test_timer_expiry(self):
        await self.simulate_pause()
        self.player._pause_expired(None)
        self.assertEqual(self.player.state, State.IDLE)
        self.assertIsNone(self.player.media_title)
        self.assertIsNone(self.player.media_image_hash)
        with self.assertRaises(HomeAssistantError):
            await self.player.async_media_play()

    async def test_stop_releases_pause(self):
        await self.simulate_pause()
        await self.player.async_media_stop()
        self.mqtt.async_publish.assert_awaited_with(
            self.player.hass, "sony-hifi/airplay/remote", "stop", qos=0, retain=False
        )
        self.assertEqual(self.player.state, State.IDLE)
        self.cancel_timer.assert_called_once()

    async def test_controller_offline_clears_pause(self):
        await self.simulate_pause()
        self.player._availability_changed(SimpleNamespace(payload="offline"))
        self.assertFalse(self.player.available)
        self.assertIsNone(self.player.state)
        self.cancel_timer.assert_called_once()

    async def test_failed_mqtt_pause_does_not_leave_hold(self):
        self.mqtt.async_publish.side_effect = RuntimeError("broker unavailable")
        with self.assertRaises(RuntimeError):
            await self.player.async_media_pause()
        self.assertFalse(self.player._stream.pause_requested)
        self.cancel_timer.assert_called_once()
        self.send("active", b"0")
        self.assertEqual(self.player.state, State.IDLE)
