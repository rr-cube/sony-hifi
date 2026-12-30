"""Contract tests for device inventory and destructive-command guards."""
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, AsyncMock, patch

from test_diagnostics import mod, DummyCoordinator, DummyCoordinatorEntity

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "pi"))
sys.path.insert(0, str(ROOT / "custom_components" / "sony_hifi"))
import bluetooth_devices as bridge
from device_state import parse_snapshot

NOW = 1770000000
PATH = "/org/bluez/hci0/dev_00_11_22_33_44_55"
OTHER = "/org/bluez/hci0/dev_00_11_22_33_44_56"

def objects(connected=True, name="iPhone", pairing=False):
    return {bridge.ADAPTER: {bridge.ADAPTER_IFACE: {"Pairable": pairing, "Discoverable": pairing}},
            PATH: {bridge.DEVICE_IFACE: {"Alias": name, "Paired": True, "Trusted": True, "Connected": connected}}}

class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.manager = bridge.Manager()
        self.manager.refresh(objects(), 0, 100)
        self.device = self.manager.devices[0]["id"]
        self.revision = self.manager.revision
        self.request = "a" * 24
        self.disconnect = Mock()
        self.remove = Mock()

    def command(self, action, at=100, request=None, revision=None, issued=None, device=None):
        parsed = (action, device or self.device, revision or self.revision, request or self.request)
        return self.manager.command(parsed, at if issued is None else issued, at, self.disconnect, self.remove)

    def test_disconnect_preserves_pairing(self):
        self.assertTrue(self.command("disconnect"))
        self.disconnect.assert_called_once_with(PATH)
        self.remove.assert_not_called()
        self.assertFalse(self.command("disconnect"))

    def test_two_step_and_consumed_nonce(self):
        self.assertFalse(self.command("confirm_remove"))
        self.assertTrue(self.command("prepare_remove"))
        self.assertFalse(self.command("confirm_remove", request="b"*24))
        self.remove.assert_not_called()
        self.assertTrue(self.command("confirm_remove", at=119))
        self.remove.assert_called_once_with(PATH)
        self.assertFalse(self.command("confirm_remove", at=119))

    def test_cancel_expiry_inventory_change_and_stale_command(self):
        self.assertFalse(self.command("prepare_remove", at=104, issued=100))
        self.assertTrue(self.command("prepare_remove"))
        self.assertTrue(self.command("cancel_remove", at=101))
        self.assertFalse(self.command("confirm_remove", at=102))
        self.assertTrue(self.command("prepare_remove", at=103))
        self.assertFalse(self.command("confirm_remove", at=123))
        self.assertTrue(self.command("prepare_remove", at=124))
        self.manager.refresh(objects(False), 0, 125)
        self.assertFalse(self.command("confirm_remove", at=125))
        self.remove.assert_not_called()

    def test_public_inventory_countdown_and_filter(self):
        obj = objects(name="00:11:22:33:44:55", pairing=True)
        obj[OTHER] = {bridge.DEVICE_IFACE: {"Alias": "nearby", "Paired": False}}
        self.manager.refresh(obj, 120, 100)
        snapshot = self.manager.public(100)
        self.assertEqual(len(snapshot["devices"]), 1)
        self.assertEqual(snapshot["devices"][0]["name"], "Bluetooth device")
        self.assertEqual(snapshot["pairing_remaining"], 120)
        self.assertNotIn(PATH, json.dumps(snapshot))
        self.assertEqual(bridge.countdown(220000000, 100), 120)
        self.assertIsNone(bridge.countdown(0, 100))
        self.assertIsNotNone(parse_snapshot(json.dumps({**snapshot, "timestamp": NOW}), NOW))

    def test_parser_rejects_bad_commands(self):
        payload = {"command":"disconnect","device_id":self.device,"revision":self.revision,"request_id":self.request}
        self.assertIsNotNone(bridge.parse_command(json.dumps(payload)))
        for invalid in ({**payload, "command":[]}, {**payload, "device_id":PATH}, {**payload, "extra":True}):
            self.assertIsNone(bridge.parse_command(json.dumps(invalid)))

class SnapshotTests(unittest.TestCase):
    def test_invalid_or_stale(self):
        m = bridge.Manager()
        m.refresh(objects(), 0, 100)
        public = {**m.public(100), "timestamp": NOW}
        self.assertEqual(list(parse_snapshot(json.dumps(public), NOW).labels()), ["iPhone"])
        for bad in ({"timestamp":NOW-45}, {"timestamp":NOW+16}, {"version":True}, {"devices":public["devices"]*2},
                    {"pending":{"device_id": "b"*24, "request_id":"a"*24,"remaining":20}},
                    {"pairing_remaining":12}):
            self.assertIsNone(parse_snapshot(json.dumps({**public, **bad}), NOW))

    def test_duplicate_names(self):
        m = bridge.Manager()
        obj = objects()
        obj[OTHER] = {bridge.DEVICE_IFACE: {"Alias":"iPhone", "Paired": True}}
        m.refresh(obj, 0, 100)
        snapshot = parse_snapshot(json.dumps({**m.public(100), "timestamp":NOW}), NOW)
        self.assertEqual(len(snapshot.labels()), 2)
        self.assertEqual(set(snapshot.labels().values()), {d["id"] for d in snapshot.devices})

class MonitorTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.mqtt = mod("homeassistant.components.mqtt", is_connected=Mock(return_value=True),
                       async_publish=AsyncMock(), async_subscribe=AsyncMock(return_value=Mock()),
                       async_subscribe_connection_status=Mock(return_value=Mock()))
        package = mod("sony_hifi_devices_test")
        package.__path__ = [str(ROOT / "custom_components" / "sony_hifi")]
        cls.schedule = Mock(return_value=Mock())
        modules = {
            "sony_hifi_devices_test": package,
            "homeassistant": mod("homeassistant"),
            "homeassistant.components": mod("homeassistant.components", mqtt=cls.mqtt),
            "homeassistant.components.mqtt": cls.mqtt,
            "homeassistant.core": mod("homeassistant.core", callback=lambda f:f),
            "homeassistant.exceptions": mod("homeassistant.exceptions", HomeAssistantError=RuntimeError),
            "homeassistant.helpers": mod("homeassistant.helpers"),
            "homeassistant.helpers.device_registry": mod("homeassistant.helpers.device_registry", DeviceInfo=dict),
            "homeassistant.helpers.event": mod("homeassistant.helpers.event", async_call_later=cls.schedule),
            "homeassistant.helpers.update_coordinator": mod("homeassistant.helpers.update_coordinator",
                CoordinatorEntity=DummyCoordinatorEntity, DataUpdateCoordinator=DummyCoordinator),
        }
        p = patch.dict(sys.modules, modules)
        p.start()
        cls.addClassCleanup(p.stop)
        cls.adapter = importlib.import_module("sony_hifi_devices_test.device_monitor")

    async def asyncSetUp(self):
        self.mqtt.async_publish.reset_mock()
        p = patch.object(self.adapter, "time", return_value=NOW)
        p.start()
        self.addCleanup(p.stop)
        self.entry = SimpleNamespace(data={"base_topic":"sony-hifi"}, title="Sony HiFi", async_on_unload=Mock())
        self.monitor = self.adapter.DeviceMonitor(object(), self.entry, "sony-hifi")
        self.manager = bridge.Manager()
        self.manager.refresh(objects(), 0, 100)
        self.state()
        self.monitor.availability_message(SimpleNamespace(payload="online"))
        self.monitor.select("iPhone")

    def state(self):
        self.monitor.state_message(SimpleNamespace(payload=json.dumps({**self.manager.public(100), "timestamp":NOW})))

    async def test_confirmation_only_for_local_prepare(self):
        device = self.manager.devices[0]["id"]
        self.manager.pending = (device, self.manager.revision, "a"*24, 120)
        self.state()
        self.assertFalse(self.monitor.eligible("confirm_remove"))
        await self.monitor.command("prepare_remove")
        self.assertFalse(self.monitor.eligible("confirm_remove"))
        args = self.mqtt.async_publish.await_args
        self.assertEqual(args.args[1], "sony-hifi/bluetooth/devices/set")
        self.assertEqual(args.kwargs, {"qos":0,"retain":False})
        payload = bridge.parse_command(args.args[2])
        self.assertTrue(self.manager.command(payload, 100, 100, Mock(), Mock()))
        self.state()
        self.assertTrue(self.monitor.eligible("confirm_remove"))
        await self.monitor.command("confirm_remove")
        self.assertFalse(self.monitor.eligible("confirm_remove"))
        self.assertEqual(json.loads(self.mqtt.async_publish.await_args.args[2])["request_id"], payload[3])

    async def test_offline_expiry_and_revision_clear_selection_or_nonce(self):
        await self.monitor.command("prepare_remove")
        self.manager.refresh(objects(False), 0, 100)
        self.state()
        self.assertIsNone(self.monitor.prepared)
        self.monitor.connection_changed(False)
        self.assertIsNone(self.monitor.selected)
        self.assertIsNone(self.monitor.data)
        self.monitor.connection_changed(True)
        self.monitor.availability_message(SimpleNamespace(payload="online"))
        self.assertIsNone(self.monitor.data)
        self.state()
        self.monitor.select("iPhone")
        self.monitor.expire(None)
        self.assertIsNone(self.monitor.data)

if __name__ == "__main__":
    unittest.main()
