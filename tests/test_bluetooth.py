"""Bluetooth public snapshot, volume and source arbitration tests."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).parents[1]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


bt = load("sony_bt_protocol", "custom_components/sony_hifi/bluetooth.py")
ap = load("sony_airplay_for_selection", "custom_components/sony_hifi/coordinator.py")
bridge = load("sony_pi_bridge", "pi/bluetooth_bridge.py")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.device = "/org/bluez/hci0/dev_TEST"
        self.player = self.device + "/player0"
        self.pcm = "/org/bluealsa/hci0/dev_TEST/a2dpsnk/source"
        self.bluez = {
            self.device: {"org.bluez.Device1": {"Connected": True}},
            self.player: {"org.bluez.MediaPlayer1": {
                "Device": self.device, "Status": "playing",
                "Track": {"Title": "Track", "Artist": "Artist", "Album": "Album"}
            }},
            "/org/bluez/hci0/dev_IGNORED/player0": {"org.bluez.MediaPlayer1": {
                "Device": "/org/bluez/hci0/dev_IGNORED", "Status": "playing",
                "Track": {"Title": "Wrong device"}
            }}
        }
        self.pcms = {self.pcm: {"org.bluealsa.PCM1": {
            "Device": self.device, "Transport": "A2DP-sink", "Mode": "source",
            "Running": True, "Codec": "SBC", "Volume": 9766, "Sequence": 1,
        }}}

    def choose(self):
        return bridge.choose_stream(self.bluez, self.pcms)

    def test_matched_device(self):
        public, pcm, player, volume = self.choose()
        self.assertEqual(public["state"], "playing")
        self.assertEqual(public["title"], "Track")
        self.assertEqual(pcm, self.pcm)
        self.assertEqual(player, self.player)
        self.assertEqual(volume, 9766)
        self.assertEqual(public["volume"], round(38/127, 4))
        self.assertNotIn("dev_TEST", json.dumps(public))
        self.assertIsNotNone(bridge.parse_command(json.dumps({"command": "pause", "session_id": public["session_id"]}).encode()))

    def test_paused_even_when_transport_running(self):
        self.bluez[self.player]["org.bluez.MediaPlayer1"]["Status"] = "paused"
        self.assertEqual(self.choose()[0]["state"], "paused")
        self.assertTrue(self.choose()[0]["running"])

    def test_nonrunning_playing_is_not_local_audio(self):
        self.pcms[self.pcm]["org.bluealsa.PCM1"]["Running"] = False
        self.assertEqual(self.choose()[0]["state"], "idle")

    def test_no_player_fallback(self):
        del self.bluez[self.player]
        d = self.choose()[0]
        self.assertEqual(d["state"], "playing")
        self.assertFalse(d["player_available"])
        self.assertTrue(d["volume_available"])

    def test_disconnect_and_wrong_transport(self):
        self.bluez[self.device]["org.bluez.Device1"]["Connected"] = False
        self.assertFalse(self.choose()[0]["connected"])
        self.bluez[self.device]["org.bluez.Device1"]["Connected"] = True
        self.pcms[self.pcm]["org.bluealsa.PCM1"]["Transport"] = "A2DP-source"
        self.assertFalse(self.choose()[0]["connected"])

    def test_volume_bounds_and_mute(self):
        self.assertEqual(bridge.step_volume(0x2626, 6), 0x2c2c)
        self.assertEqual(bridge.step_volume(0x7f7f, 6), 0x7f7f)
        self.assertEqual(bridge.step_volume(0x0000, -6), 0x0000)
        self.assertEqual(bridge.step_volume(0x8026, -6), 0x8020)
        self.assertAlmostEqual(bridge.bluetooth_volume(0xA6A6), 38/127)

    def test_invalid_commands_are_rejected(self):
        for command in [b"pause", b"[]", b'{"command":"shell","session_id":"aaaaaaaaaaaaaaaaaaaaaaaa"}',
                        b'{"command":[],"session_id":"aaaaaaaaaaaaaaaaaaaaaaaa"}',
                        b'{"command":"play","session_id":"not_a_token"}']:
            self.assertIsNone(bridge.parse_command(command))


class SnapshotAndSelectionTests(unittest.TestCase):
    def setUp(self):
        self.bluetooth = bt.BluetoothState()
        self.airplay = ap.AirPlayState()
        self.selector = bt.SourceSelector()

    def send(self, state, **kwargs):
        return self.bluetooth.update(json.dumps({
            "connected": True, "session_id": "a"*24,
            "state": state, "title": "BT track", "volume": 0.3,
            "player_available": True, "volume_available": True,
            **kwargs
        }))

    def select(self, online=True):
        return self.selector.update(self.airplay, self.bluetooth, online)

    def test_parser_and_disconnect(self):
        self.assertTrue(self.send("paused", running=True))
        self.assertEqual(self.bluetooth.state, "paused")
        self.assertFalse(self.send("paused", running=True))
        self.assertFalse(self.bluetooth.update('{"connected": true, "state":"bogus"}'))
        self.assertTrue(self.bluetooth.update('{"connected": false, "state":"idle"}'))
        self.assertIsNone(self.bluetooth.title)
        self.assertFalse(self.bluetooth.player_available)

    def test_source_prefers_playing_and_recent_start(self):
        self.send("paused")
        self.assertEqual(self.select(), bt.BLUETOOTH)
        self.airplay.update("playing", b"1")
        self.assertEqual(self.select(), bt.AIRPLAY)
        self.send("playing")
        self.assertEqual(self.select(), bt.BLUETOOTH)
        # Repeated AP metadata does not steal focus from the newer source.
        self.airplay.update("title", b"Other track")
        self.assertEqual(self.select(), bt.BLUETOOTH)
        self.send("paused")
        self.assertEqual(self.select(), bt.AIRPLAY)
        self.airplay.update("active", b"0")
        self.assertEqual(self.select(), bt.BLUETOOTH)
        self.bluetooth.update('{"connected": false, "state":"idle"}')
        self.assertIsNone(self.select())

    def test_unavailable_bluetooth_not_selected(self):
        self.send("playing")
        self.assertIsNone(self.select(online=False))
        self.assertEqual(self.select(), bt.BLUETOOTH)
        self.assertIsNone(self.select(online=False))

    def test_invalid_volume_is_not_controllable(self):
        self.send("playing", volume=10**1000)
        self.assertIsNone(self.bluetooth.volume)
        self.assertFalse(self.bluetooth.volume_available)
