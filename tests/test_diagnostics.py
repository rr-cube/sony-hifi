"""Contract tests for the Pi metrics, snapshot protocol and MQTT lifetime."""
import importlib
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "pi"))
sys.path.insert(0, str(ROOT / "custom_components" / "sony_hifi"))
import diagnostics_bridge as bridge
from diagnostics_state import MAX_AGE, SERVICES, parse_snapshot

NOW = 1770000000


def example(**overrides):
    data = {
        "version": 1, "timestamp": NOW, "temperature": 44.1, "uptime": 123.0,
        "wifi_signal": -40, "memory_percent": 31.7, "disk_percent": 24.0,
        "services": dict.fromkeys(SERVICES, "active"),
    }
    data.update(overrides)
    return json.dumps(data)


class PiTests(unittest.TestCase):
    def test_memory_available(self):
        self.assertEqual(bridge.memory_percent("MemTotal: 2000 kB\nMemAvailable: 1500 kB"), 25)
        self.assertIsNone(bridge.memory_percent("MemTotal: 0 kB\nMemAvailable: 0 kB"))
        self.assertIsNone(bridge.memory_percent("MemTotal: 1000 kB"))
        self.assertIsNone(bridge.memory_percent("MemTotal: 1000 kB\nMemAvailable: 2000 kB"))

    def test_wifi_signal(self):
        self.assertEqual(bridge.wifi_signal("Connected to test\n\tsignal: -40 dBm\n"), -40)
        self.assertIsNone(bridge.wifi_signal("Not connected."))
        self.assertIsNone(bridge.wifi_signal("signal: -400 dBm"))

    def test_services(self):
        text = "Id=nqptp.service\nLoadState=loaded\nActiveState=active\n\n"
        text += "Id=bluealsa.service\nLoadState=loaded\nActiveState=failed\n\n"
        text += "Id=sony-hifi-controller.service\nLoadState=not-found\nActiveState=inactive\n"
        states = bridge.service_states(text)
        self.assertEqual(states["nqptp"], "active")
        self.assertEqual(states["bluealsa"], "failed")
        self.assertEqual(states["sony-hifi-controller"], "not-found")
        self.assertEqual(states["shairport-sync"], "unknown")
        self.assertEqual(tuple(states), SERVICES)

    def test_collection_contract(self):
        with patch.object(bridge, "command_output", return_value=""):
            data = bridge.collect()
        self.assertEqual(set(data["services"]), set(SERVICES))
        self.assertIsNone(data["wifi_signal"])
        snapshot = parse_snapshot(json.dumps(data, allow_nan=False), bridge.time())
        self.assertIsNotNone(snapshot)
        self.assertIsNone(snapshot.active_services)


class SnapshotTests(unittest.TestCase):
    def test_valid(self):
        snap = parse_snapshot(example(), NOW)
        self.assertEqual(snap.values["wifi_signal"], -40)
        self.assertEqual(snap.active_services, len(SERVICES))

    def test_unknown_not_reported_as_zero(self):
        snap = parse_snapshot(example(services={"bluealsa": "failed"}), NOW)
        self.assertIsNone(snap.active_services)
        snap = parse_snapshot(example(services=dict.fromkeys(SERVICES, "inactive")), NOW)
        self.assertEqual(snap.active_services, 0)
        data = dict.fromkeys(SERVICES, "active")
        data["nqptp"] = "not-found"
        self.assertEqual(parse_snapshot(example(services=data), NOW).active_services, 6)

    def test_bad_values_and_unknown_keys(self):
        snap = parse_snapshot(example(temperature=True, uptime=-1, wifi_signal=[],
                                      memory_percent=101, disk_percent=float("nan"),
                                      services={"nqptp": []}), NOW)
        self.assertEqual(set(snap.values.values()), {None})
        self.assertEqual(snap.services["nqptp"], "unknown")

    def test_stale_and_future_timestamp(self):
        self.assertIsNone(parse_snapshot(example(timestamp=NOW - MAX_AGE - 1), NOW))
        self.assertIsNone(parse_snapshot(example(timestamp=NOW + 16), NOW))
        self.assertIsNone(parse_snapshot(example(timestamp=10**100), NOW))
        self.assertIsNone(parse_snapshot(example(version=True), NOW))
        self.assertIsNone(parse_snapshot("{", NOW))


def mod(name, **attrs):
    m = ModuleType(name)
    m.__dict__.update(attrs)
    return m


class DummyCoordinator:
    def __init__(self, *args, **kwargs):
        self.data = None
        self.last_update_success = True

    def async_set_updated_data(self, data):
        self.data = data


class DummyCoordinatorEntity:
    def __init__(self, coordinator):
        self.coordinator = coordinator

    @property
    def available(self):
        return True


class DummySensor:
    pass


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.mqtt = mod("homeassistant.components.mqtt",
                       is_connected=Mock(return_value=True),
                       async_subscribe=AsyncMock(return_value=Mock()),
                       async_subscribe_connection_status=Mock(return_value=Mock()))
        cls.timer = Mock()
        cls.schedule = Mock(return_value=cls.timer)
        package = mod("sony_hifi_diagnostics_test")
        package.__path__ = [str(ROOT / "custom_components" / "sony_hifi")]
        modules = {
            "sony_hifi_diagnostics_test": package,
            "homeassistant": mod("homeassistant"),
            "homeassistant.components": mod("homeassistant.components", mqtt=cls.mqtt),
            "homeassistant.components.mqtt": cls.mqtt,
            "homeassistant.components.sensor": mod(
                "homeassistant.components.sensor", SensorEntity=DummySensor,
                SensorEntityDescription=SimpleNamespace,
                SensorDeviceClass=SimpleNamespace(TEMPERATURE="temperature", DURATION="duration",
                                                 SIGNAL_STRENGTH="signal_strength"),
                SensorStateClass=SimpleNamespace(MEASUREMENT="measurement"),
            ),
            "homeassistant.config_entries": mod("homeassistant.config_entries", ConfigEntry=object),
            "homeassistant.const": mod(
                "homeassistant.const", EntityCategory=SimpleNamespace(DIAGNOSTIC="diagnostic"),
                PERCENTAGE="%", UnitOfTemperature=SimpleNamespace(CELSIUS="°C"),
                UnitOfTime=SimpleNamespace(SECONDS="s"), SIGNAL_STRENGTH_DECIBELS_MILLIWATT="dBm",
            ),
            "homeassistant.core": mod("homeassistant.core", HomeAssistant=object, callback=lambda fn: fn),
            "homeassistant.helpers": mod("homeassistant.helpers"),
            "homeassistant.helpers.device_registry": mod("homeassistant.helpers.device_registry", DeviceInfo=dict),
            "homeassistant.helpers.entity_platform": mod("homeassistant.helpers.entity_platform", AddEntitiesCallback=object),
            "homeassistant.helpers.event": mod("homeassistant.helpers.event", async_call_later=cls.schedule),
            "homeassistant.helpers.update_coordinator": mod(
                "homeassistant.helpers.update_coordinator", CoordinatorEntity=DummyCoordinatorEntity,
                DataUpdateCoordinator=DummyCoordinator,
            ),
        }
        p = patch.dict(sys.modules, modules)
        p.start()
        cls.addClassCleanup(p.stop)
        cls.adapter = importlib.import_module("sony_hifi_diagnostics_test.sensor")

    async def asyncSetUp(self):
        self.schedule.reset_mock()
        self.timer.reset_mock()
        clock = patch.object(self.adapter, "time", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.entry = SimpleNamespace(data={"base_topic": "sony-hifi"}, title="Sony HiFi",
                                     async_on_unload=Mock())
        self.monitor = self.adapter.DiagnosticsMonitor(object(), self.entry, "sony-hifi")
        self.sensor = self.adapter.DiagnosticsSensor(
            self.entry, self.monitor.coordinator, self.adapter.SENSORS[0]
        )

    def state(self, payload):
        self.monitor.state_message(SimpleNamespace(payload=payload))

    def availability(self, payload):
        self.monitor.availability_message(SimpleNamespace(payload=payload))

    async def test_retained_snapshot_and_availability_either_order(self):
        self.state(example())
        self.assertFalse(self.sensor.available)
        self.availability("online")
        self.assertTrue(self.sensor.available)
        self.assertEqual(self.sensor.native_value, 44.1)
        self.availability("offline")
        self.assertFalse(self.sensor.available)
        self.availability("online")
        self.assertFalse(self.sensor.available)
        self.state(example(temperature=41))
        self.assertEqual(self.sensor.native_value, 41)

    async def test_heartbeat_expiry_and_stale_payload(self):
        self.availability("online")
        self.state(example(timestamp=NOW - 30))
        self.assertEqual(self.schedule.call_args.args[1], 60)
        self.monitor.expire(None)
        self.assertFalse(self.sensor.available)
        self.state(example(timestamp=NOW - 100))
        self.assertFalse(self.sensor.available)
        self.state(example())
        self.assertTrue(self.sensor.available)

    async def test_disconnect_and_invalid_update(self):
        self.availability("online")
        self.state(example())
        self.state("invalid")
        self.assertEqual(self.sensor.native_value, 44.1)
        self.monitor.connection_changed(False)
        self.assertFalse(self.sensor.available)
        self.state(example())
        self.monitor.connection_changed(True)
        self.availability("online")
        self.assertFalse(self.sensor.available)
        self.state(example())
        self.assertTrue(self.sensor.available)

    async def test_status_attributes(self):
        sensor = self.adapter.DiagnosticsSensor(
            self.entry, self.monitor.coordinator, self.adapter.SENSORS[-1]
        )
        self.availability("online")
        self.state(example())
        self.assertEqual(sensor.native_value, len(SERVICES))
        self.assertEqual(sensor.extra_state_attributes["bluealsa"], "active")
        self.assertEqual(sensor.extra_state_attributes["total_services"], 7)
        self.assertEqual(sensor._attr_unique_id, "sony-hifi_diagnostic_active_services")

    async def test_setup_cleanup_registered(self):
        await self.monitor.subscribe(self.entry)
        self.assertEqual(self.entry.async_on_unload.call_count, 4)
        self.assertEqual(self.mqtt.async_subscribe.await_args_list[-1].args[1], "sony-hifi/diagnostics/state")
