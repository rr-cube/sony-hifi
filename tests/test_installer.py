"""Filesystem/systemctl contract tests without root or a running systemd."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import sys

PI = Path(__file__).parents[1] / "pi"
sys.path.insert(0, str(PI))
import install as manager


class FakeSystemd:
    def __init__(self):
        self.units = {}
        self.fail_start = None
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append(args)
        action, unit = args[1], args[-1]
        status = self.units.get(unit, {})
        output, error, code = "", "", 0
        if action == "show":
            if not status:
                output = "LoadState=not-found\nActiveState=inactive\n"
            else:
                output = (
                    f"LoadState={status.get('load', 'loaded')}\n"
                    f"UnitFileState={'enabled' if status.get('enabled') else 'disabled'}\n"
                    f"ActiveState={'active' if status.get('active') else 'inactive'}\n"
                    f"FragmentPath=/etc/systemd/system/{unit}\n"
                )
        elif action == "stop":
            if status:
                status["active"] = False
        elif action == "enable":
            self.units.setdefault(unit, {})["enabled"] = True
        elif action == "disable":
            if status:
                status["enabled"] = False
        elif action == "start":
            if unit == self.fail_start:
                self.fail_start = None
                code, error = 1, "simulated failure"
            else:
                self.units.setdefault(unit, {})["active"] = True
        elif action == "is-active":
            code = 0 if status.get("active") else 3
            output = "active\n" if not code else "inactive\n"
        elif action == "is-enabled":
            output = "enabled\n" if status.get("enabled") else "disabled\n"
        return SimpleNamespace(returncode=code, stdout=output, stderr=error)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.systemd = FakeSystemd()
        self.install = manager.Installer(PI, self.root, self.systemd, sleep=lambda _: None)
        self.preflight = patch.object(self.install, "preflight")
        self.preflight.start()
        self.addCleanup(self.preflight.stop)
        self.legacy = self.install.path(Path("/opt/sony-hifi/controller.py"))
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_text("legacy unchanged")
        for unit in manager.BRIDGE_UNITS:
            self.systemd.units[unit] = {"active": True, "enabled": True}
            path = self.install.path(manager.UNITS / unit)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"old {unit}")

    def test_payload_and_hash_verification(self):
        prepared = manager.verify_payload(PI, manager.ALL_FILES)
        self.assertEqual(len(prepared), 12)
        with tempfile.TemporaryDirectory() as tmp:
            import shutil
            source = Path(tmp) / "pi"
            shutil.copytree(PI, source, ignore=shutil.ignore_patterns("__pycache__"))
            (source / "diagnostics_bridge.py").write_text("corrupted")
            with self.assertRaises(manager.InstallError):
                manager.verify_payload(source, manager.BRIDGE_FILES)

    def test_existing_update_then_rollback(self):
        self.install.install(update=True)
        self.assertIn("ExecStart", self.install.path(manager.UNITS / manager.BRIDGE_UNITS[0]).read_text())
        self.assertEqual(self.legacy.read_text(), "legacy unchanged")
        self.assertTrue(self.install.path(manager.LIB / "bluetooth-bridge.py").is_file())
        self.install.rollback()
        self.assertEqual(self.install.path(manager.UNITS / manager.BRIDGE_UNITS[0]).read_text(),
                         f"old {manager.BRIDGE_UNITS[0]}")
        self.assertFalse(self.install.path(manager.LIB / "bluetooth-bridge.py").exists())
        self.assertTrue(self.systemd.units[manager.BRIDGE_UNITS[0]]["active"])
        self.assertFalse(self.install.state()["history"])

    def test_update_adds_new_device_service_and_rolls_back(self):
        unit = manager.DEVICE_UNIT
        unit_file = self.install.path(manager.UNITS / unit)
        script = self.install.path(manager.LIB / "bluetooth-devices.py")
        unit_file.unlink()
        self.systemd.units.pop(unit)
        self.install.install(update=True, dry_run=True)
        self.assertFalse(unit_file.exists())
        self.install.install(update=True)
        self.assertTrue(unit_file.exists())
        self.assertTrue(script.exists())
        self.assertTrue(self.systemd.units[unit]["active"])
        self.install.rollback()
        self.assertFalse(unit_file.exists())
        self.assertFalse(script.exists())
        self.assertFalse(self.systemd.units[unit]["active"])
        self.assertTrue(self.systemd.units[manager.BRIDGE_UNITS[0]]["active"])

    def test_ir_is_opt_in_and_transactional(self):
        unit = manager.IR_UNIT
        unit_file = self.install.path(manager.UNITS / unit)
        script = self.install.path(manager.LIB / "ir-bridge.py")
        self.install.install(update=True)
        self.assertFalse(unit_file.exists())
        self.assertFalse(script.exists())
        self.install.rollback()
        self.install.install(update=True, with_ir=True, dry_run=True)
        self.assertFalse(unit_file.exists())
        self.install.install(update=True, with_ir=True)
        self.assertTrue(unit_file.exists())
        self.assertTrue(script.exists())
        self.assertTrue(self.systemd.units[unit]["active"])
        self.install.rollback()
        self.assertFalse(unit_file.exists())
        self.assertFalse(script.exists())
        self.assertFalse(self.systemd.units[unit]["active"])

    def test_ir_preflight_fails_before_changes(self):
        original = self.install.run
        def fail_ir(args, **kwargs):
            if args[0] == sys.executable:
                return SimpleNamespace(returncode=1, stdout="", stderr="no sender")
            return original(args, **kwargs)
        self.install.run = fail_ir
        with self.assertRaisesRegex(manager.InstallError, "IR hardware"):
            self.install.install(update=True, with_ir=True)
        self.assertFalse(any(args[1] == "stop" for args in self.systemd.calls))

    def test_failed_install_restores_previous_state(self):
        self.systemd.fail_start = manager.BRIDGE_UNITS[-1]
        with self.assertRaises(manager.InstallError):
            self.install.install(update=True)
        for unit in manager.BRIDGE_UNITS:
            self.assertEqual(self.install.path(manager.UNITS / unit).read_text(), f"old {unit}")
            self.assertTrue(self.systemd.units[unit]["active"])
        self.assertIsNone(self.install.state()["pending"])

    def test_masked_refusal(self):
        self.systemd.units[manager.BRIDGE_UNITS[0]]["load"] = "masked"
        with self.assertRaisesRegex(manager.InstallError, "masked"):
            self.install.install(update=True)
        self.assertEqual(self.install.path(manager.UNITS / manager.BRIDGE_UNITS[0]).read_text(),
                         f"old {manager.BRIDGE_UNITS[0]}")
        self.assertFalse(any(args[1] == "stop" for args in self.systemd.calls))

    def test_dry_run_does_not_replace_payload(self):
        self.install.install(update=True, dry_run=True)
        self.assertFalse(self.install.path(manager.LIB / "bluetooth-bridge.py").exists())
        self.assertFalse(any(args[1] == "stop" for args in self.systemd.calls))

    def test_initial_install_rollback_removes_only_managed_files(self):
        for unit in manager.BRIDGE_UNITS:
            self.install.path(manager.UNITS / unit).unlink()
            self.systemd.units.pop(unit)
        self.install.install()
        self.install.rollback()
        for unit in manager.BRIDGE_UNITS:
            self.assertFalse(self.install.path(manager.UNITS / unit).exists())
        self.assertEqual(self.legacy.read_text(), "legacy unchanged")

    def test_rollback_restores_disabled_and_inactive_state(self):
        old = manager.BRIDGE_UNITS[0]
        self.systemd.units[old] = {"enabled": False, "active": False}
        self.install.install()
        self.install.rollback()
        self.assertFalse(self.systemd.units[old]["enabled"])
        self.assertFalse(self.systemd.units[old]["active"])

    def test_pending_recovery(self):
        with self.install.lock():
            files = manager.verify_payload(PI, manager.BRIDGE_FILES)
            snapshot = self.install.snapshot(files, manager.BRIDGE_UNITS)
            self.install.save_state({"history": [], "pending": snapshot})
            self.install.apply(files, manager.BRIDGE_UNITS)
        with self.assertRaises(manager.InstallError):
            self.install.install()
        self.install.rollback()
        self.assertEqual(self.install.path(manager.UNITS / manager.BRIDGE_UNITS[0]).read_text(),
                         f"old {manager.BRIDGE_UNITS[0]}")

    def test_fresh_install_and_rollback(self):
        for unit in manager.BRIDGE_UNITS:
            self.install.path(manager.UNITS / unit).unlink()
        self.systemd.units.clear()
        self.legacy.unlink()
        self.install.install(fresh=True)
        for unit in manager.ALL_UNITS:
            self.assertTrue(self.systemd.units[unit]["active"])
        self.assertTrue(self.install.path(Path("/usr/local/bin/sony-bt")).is_file())
        self.install.rollback()
        self.assertFalse(self.install.path(Path("/usr/local/bin/sony-bt")).exists())
        for unit in manager.ALL_UNITS:
            self.assertFalse(self.install.path(manager.UNITS / unit).exists())

    def test_config_credential_permissions(self):
        path = self.root / "mqtt.conf"
        path.write_text("[MQTT]\nhost=broker\nport=1883\nusername=test\npassword=test%secret\nbase_topic=sony-hifi\ndiscovery_prefix=homeassistant\n")
        path.chmod(0o644)
        with self.assertRaises(manager.InstallError):
            manager.verify_config(path)
        path.chmod(0o600)
        manager.verify_config(path)


if __name__ == "__main__":
    unittest.main()
