"""Hardware-independent SIRC and MQTT command contract tests."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from test_diagnostics import mod, DummyCoordinator, DummyCoordinatorEntity

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "pi"))
sys.path.insert(0, str(ROOT / "custom_components" / "sony_hifi"))
import ir_bridge as bridge
from ir_state import parse_snapshot, ACTIONS

NOW = 1770000000
BITS = "010100101010"
CONFIG = {"version":1,"tx":"/sys/devices/platform/tx","rx":"/sys/devices/platform/rx",
          "actions":{"volume_up":{"bits":BITS,"verified":True},"power_toggle":{"bits":BITS,"verified":False}}}

def config():
    return json.loads(json.dumps(CONFIG))

def snapshot(**overrides):
    data = {"version":1,"timestamp":NOW,"session":"a"*24,"actions":["volume_up"]}
    return json.dumps({**data, **overrides})

class SIRCTests(unittest.TestCase):
    def test_waveform_and_capture_roundtrip(self):
        for bits in (BITS, "01"*7+"1", "1"*20, "0"*20):
            with self.subTest(bits=bits):
                raw = bridge.waveform(bits)
                self.assertEqual(bridge.decode_capture(raw), bits)
                values = [int(line.split()[1]) for line in raw.splitlines()[1:]]
                length = 1+2*len(bits)
                self.assertEqual(sum(values[:length+1]),45000)
                self.assertEqual(sum(values[length+1:2*(length+1)]),45000)
                self.assertEqual(len(values), length*3+2)
                self.assertTrue(raw.startswith("carrier 40000\n"))
                self.assertLess(sum(values),135000)

    def test_reject_noise_malformed_frames_conflicting_repeats(self):
        one = bridge.waveform("1"*20).splitlines()
        two = bridge.waveform("0"*20).splitlines()
        # Separate two otherwise valid but different 20-bit frames.
        conflict = "\n".join(one[:43]+two[1:42])
        for raw in ("", "pulse 600\nspace 600", "pulse 2400\nspace 200\npulse 600",
                    bridge.waveform(BITS).replace("carrier 40000","carrier 56000"),
                    conflict, "not a pulse"):
            with self.subTest(raw=raw[:90]):
                with self.assertRaises(bridge.IRError):
                    bridge.decode_capture(raw)

    def test_capture_cmd_uses_oneshot_and_mode2(self):
        with patch.object(bridge.subprocess,"run",return_value=SimpleNamespace(stdout=bridge.waveform(BITS))) as run:
            self.assertEqual(bridge.capture("/dev/lirc0"),BITS)
            self.assertIn("--oneshot",run.call_args.args[0])
            self.assertIn("--mode2",run.call_args.args[0])
            self.assertEqual(run.call_args.kwargs["timeout"],15)

    def test_transmit_uses_bounded_file_no_shell(self):
        def fake_run(args, **kwargs):
            self.assertEqual(args[:2], [bridge.IR_CTL, "--device=/dev/lirc1"])
            self.assertEqual(Path(args[-1].split("=",1)[1]).read_text(),bridge.waveform(BITS))
            self.assertTrue(kwargs["check"])
            self.assertEqual(kwargs["timeout"],3)
            self.assertFalse(kwargs.get("shell",False))
        with patch.object(bridge.subprocess,"run",side_effect=fake_run):
            bridge.transmit("/dev/lirc1",BITS)

class ConfigGateTests(unittest.TestCase):
    def test_protocol_actions_match(self):
        self.assertEqual(bridge.ACTIONS,ACTIONS)
        self.assertEqual(bridge.published_actions(config()),["volume_up"])

    def test_bad_config(self):
        for bad in ({"tx":"/dev/lirc0"}, {"actions":{"custom":{"bits":BITS,"verified":True}}},
                    {"actions":{"cd":{"bits":"0"*7,"verified":True}}},
                    {"actions":{"cd":{"bits":BITS,"verified":1}}}):
            with self.assertRaises(bridge.IRError):
                bridge.validate_config({**config(),**bad})

    def test_gate_requires_verification_session_and_nonduplicate(self):
        gate = bridge.Gate()
        cfg = config()
        self.assertFalse(gate.authorize(("power_toggle",gate.session,"a"*24),cfg,1))
        self.assertTrue(gate.authorize(("volume_up",gate.session,"a"*24),cfg,1))
        self.assertFalse(gate.authorize(("volume_up",gate.session,"a"*24),cfg,2))
        self.assertFalse(gate.authorize(("volume_up",gate.session,"b"*24),cfg,1.1))
        self.assertFalse(gate.authorize(("volume_up",gate.session,"b"*24),cfg,2))
        old = gate.session
        gate.reset()
        self.assertFalse(gate.authorize(("volume_up",old,"c"*24),cfg,3))
        self.assertTrue(gate.authorize(("volume_up",gate.session,"c"*24),cfg,3))

    def test_request_validation_and_expiry(self):
        data = {"action":"volume_up","session":"a"*24,"request_id":"b"*24,"issued_at":NOW}
        self.assertEqual(bridge.parse_request(json.dumps(data),NOW),("volume_up","a"*24,"b"*24))
        for bad in ({"action":"exec"}, {"session":"x"*24}, {"issued_at":NOW-4},
                    {"issued_at":NOW+2}, {"issued_at":float("nan")}, {"extra":"raw"}):
            self.assertIsNone(bridge.parse_request(json.dumps({**data,**bad}),NOW))

    def test_config_persistence_and_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/"ir"
            path = directory/"config.json"
            with patch.object(bridge,"STATE",directory), patch.object(bridge,"CONFIG",path):
                with bridge.locked(create=True):
                    bridge.save_config(config())
                    self.assertEqual(bridge.load_config(),config())
                    self.assertEqual(path.stat().st_mode & 0o777,0o600)
                    with self.assertRaises(bridge.IRError):
                        with bridge.locked():
                            pass
                path.chmod(0o644)
                with self.assertRaises(bridge.IRError):
                    bridge.load_config()

    def test_device_resolution_is_by_physical_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"lirc0").touch()
            (root/"lirc2").touch()
            with patch.object(bridge,"SYSFS",root), patch.object(bridge,"identity",side_effect=lambda d: config()["tx"] if d.endswith("2") else config()["rx"]), patch.object(bridge,"check_device",return_value=config()["tx"]):
                self.assertEqual(bridge.resolve_device(config()["tx"],True),"/dev/lirc2")

class SnapshotTests(unittest.TestCase):
    def test_snapshot_valid_and_wrong_shape(self):
        self.assertEqual(parse_snapshot(snapshot(),NOW).actions,("volume_up",))
        for invalid in ({"timestamp":NOW-45},{"timestamp":NOW+16},{"session":"x"*24},
                        {"actions":["exec"]},{"actions":["volume_up","volume_up"]},{"version":True}):
            self.assertIsNone(parse_snapshot(snapshot(**invalid),NOW))

class MonitorTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.mqtt=mod("homeassistant.components.mqtt",is_connected=Mock(return_value=True),
                     async_publish=AsyncMock(),async_subscribe=AsyncMock(return_value=Mock()),
                     async_subscribe_connection_status=Mock(return_value=Mock()))
        pkg=mod("sony_ir_test")
        pkg.__path__=[str(ROOT/"custom_components"/"sony_hifi")]
        cls.schedule=Mock(return_value=Mock())
        modules={
            "sony_ir_test":pkg,
            "homeassistant":mod("homeassistant"),
            "homeassistant.components":mod("homeassistant.components",mqtt=cls.mqtt),
            "homeassistant.components.mqtt":cls.mqtt,
            "homeassistant.components.button":mod("homeassistant.components.button",ButtonEntity=type("DummyButton",(),{})),
            "homeassistant.core":mod("homeassistant.core",callback=lambda f:f),
            "homeassistant.exceptions":mod("homeassistant.exceptions",HomeAssistantError=RuntimeError),
            "homeassistant.helpers":mod("homeassistant.helpers"),
            "homeassistant.helpers.event":mod("homeassistant.helpers.event",async_call_later=cls.schedule),
            "homeassistant.helpers.device_registry":mod("homeassistant.helpers.device_registry",DeviceInfo=dict),
            "homeassistant.helpers.update_coordinator":mod("homeassistant.helpers.update_coordinator",DataUpdateCoordinator=DummyCoordinator,
                                                          CoordinatorEntity=DummyCoordinatorEntity)}
        p=patch.dict(sys.modules,modules)
        p.start()
        cls.addClassCleanup(p.stop)
        cls.adapter=importlib.import_module("sony_ir_test.ir_monitor")
        cls.buttons=importlib.import_module("sony_ir_test.button")

    async def asyncSetUp(self):
        self.mqtt.async_publish.reset_mock()
        p=patch.object(self.adapter,"time",return_value=NOW)
        p.start()
        self.addCleanup(p.stop)
        self.entry=SimpleNamespace(async_on_unload=Mock())
        self.monitor=self.adapter.IRMonitor(object(),self.entry,"sony-hifi")

    def state(self,payload):
        self.monitor.state_message(SimpleNamespace(payload=payload))

    def availability(self,value):
        self.monitor.availability_message(SimpleNamespace(payload=value))

    async def test_no_hardware_and_verified_action_only(self):
        self.assertFalse(self.monitor.eligible("volume_up"))
        self.state(snapshot())
        self.assertFalse(self.monitor.eligible("volume_up"))
        self.availability("online")
        self.assertTrue(self.monitor.eligible("volume_up"))
        with self.assertRaises(RuntimeError):
            await self.monitor.command("power_toggle")
        await self.monitor.command("volume_up")
        args=self.mqtt.async_publish.await_args
        self.assertEqual(args.args[1],"sony-hifi/ir/set")
        self.assertEqual(args.kwargs,{"qos":0,"retain":False})
        self.assertIsNotNone(bridge.parse_request(args.args[2],NOW))
        self.state(snapshot(actions=[]))
        self.assertFalse(self.monitor.eligible("volume_up"))

    async def test_buttons_created_only_after_verified_snapshot(self):
        monitor = self.monitor
        monitor.coordinator.async_add_listener = Mock(return_value=Mock())
        bt = SimpleNamespace(ir=monitor,coordinator=DummyCoordinator(),eligible=lambda _:False)
        entry = SimpleNamespace(data={"base_topic":"sony-hifi"},title="Sony HiFi",
                                runtime_data=bt,async_on_unload=Mock())
        add = Mock()
        await self.buttons.async_setup_entry(object(),entry,add)
        self.assertEqual(len(add.call_args.args[0]),4)
        listener=monitor.coordinator.async_add_listener.call_args.args[0]
        self.availability("online")
        listener()
        self.assertEqual(add.call_count,1)
        self.state(snapshot())
        listener()
        entity=add.call_args.args[0][0]
        self.assertEqual(entity._attr_unique_id,"sony-hifi_ir_volume_up")
        self.assertTrue(entity.available)
        listener()
        self.assertEqual(add.call_count,2)
        self.availability("offline")
        self.assertFalse(entity.available)
        listener()
        self.assertEqual(add.call_count,2)

    async def test_expiry_offline_and_broker_loss(self):
        self.availability("online")
        self.state(snapshot())
        self.monitor.expire(None)
        self.assertFalse(self.monitor.eligible("volume_up"))
        self.state(snapshot())
        self.monitor.connection_changed(False)
        self.assertFalse(self.monitor.eligible("volume_up"))
        self.state(snapshot())
        self.monitor.connection_changed(True)
        self.availability("online")
        self.assertFalse(self.monitor.eligible("volume_up"))
        self.state(snapshot(timestamp=NOW-46))
        self.assertFalse(self.monitor.eligible("volume_up"))

if __name__=="__main__":
    unittest.main()
