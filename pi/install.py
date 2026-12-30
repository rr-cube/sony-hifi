#!/usr/bin/env python3
"""Transactional installer for the Sony HiFi project-owned Pi services.

Run from a verified local release checkout; does not download or install packages,
alter Shairport/BlueALSA configuration, or overwrite MQTT credentials.
"""
import argparse
import ast
import configparser
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import uuid

PI = Path(__file__).resolve().parent
CONFIG = Path("/etc/sony-hifi-mqtt.conf")
STATE = Path("/var/lib/sony-hifi-installer")
LIB = Path("/usr/local/lib/sony-hifi")
UNITS = Path("/etc/systemd/system")
DEVICE_UNIT = "sony-hifi-bt-devices.service"
BRIDGE_UNITS = ("sony-hifi-bt-bridge.service", "sony-hifi-diagnostics.service", DEVICE_UNIT)
BASE_UNITS = ("sony-bluetooth-agent.service", "sony-bluetooth.service", "sony-hifi-controller.service")
BASE_FILES = (
    ("base/bluetooth_agent.py", LIB / "bluetooth-agent.py", 0o644),
    ("base/controller.py", LIB / "controller.py", 0o644),
    ("base/sony-bt", Path("/usr/local/bin/sony-bt"), 0o755),
    *((f"base/{unit}", UNITS / unit, 0o644) for unit in BASE_UNITS),
)
BRIDGE_FILES = (
    ("bluetooth_bridge.py", LIB / "bluetooth-bridge.py", 0o644),
    ("diagnostics_bridge.py", LIB / "diagnostics-bridge.py", 0o644),
    ("bluetooth_devices.py", LIB / "bluetooth-devices.py", 0o644),
    *((unit, UNITS / unit, 0o644) for unit in BRIDGE_UNITS),
)
IR_UNIT = "sony-hifi-ir.service"
IR_FILES = (("ir_bridge.py", LIB / "ir-bridge.py", 0o644), (IR_UNIT, UNITS / IR_UNIT, 0o644))
ALL_FILES = BASE_FILES + BRIDGE_FILES
ALL_UNITS = BASE_UNITS + BRIDGE_UNITS


class InstallError(RuntimeError):
    pass


def atomic_write(path, data, mode, owner=None):
    """Write all bytes before replacing the target; never follow its symlink."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".sony-hifi-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            if owner is not None:
                current = os.fstat(stream.fileno())
                if (current.st_uid, current.st_gid) != tuple(owner):
                    os.fchown(stream.fileno(), *owner)
            os.fsync(stream.fileno())
        os.replace(name, path)
        dirfd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def secure_directory(path, mode):
    path.mkdir(parents=True, exist_ok=True, mode=mode)
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
        raise InstallError(f"Unsafe directory ownership or permissions: {path}")


def verify_config(path):
    if path.is_symlink() or not path.is_file():
        raise InstallError("Missing or unsafe MQTT config. Run configure first.")
    st = path.stat()
    if st.st_uid != os.geteuid() or st.st_mode & 0o077:
        raise InstallError("MQTT config must be owner-only (root:root, chmod 600).")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path)
        cfg = parser["MQTT"]
        if not cfg["host"] or not 1 <= int(cfg["port"]) <= 65535:
            raise ValueError()
        if not cfg["username"] or not cfg["password"]:
            raise ValueError()
        if not valid_topic(cfg["base_topic"]) or not valid_topic(cfg["discovery_prefix"]):
            raise ValueError()
    except (ValueError, KeyError, configparser.Error):
        raise InstallError("Invalid MQTT configuration; check required fields without exposing the password.") from None


def valid_topic(value):
    return bool(value) and len(value) <= 128 and all(
        re.fullmatch(r"[a-zA-Z0-9_.-]+", part) for part in value.split("/")
    )


def configure(path=CONFIG):
    if path.exists() or path.is_symlink():
        raise InstallError(f"{path} already exists. It has not been changed.")
    host = input("MQTT broker hostname/IP: ").strip()
    port = input("MQTT port [1883]: ").strip() or "1883"
    user = input("MQTT username: ").strip()
    password = getpass.getpass("MQTT password (not displayed): ")
    base = input("MQTT base topic [sony-hifi]: ").strip() or "sony-hifi"
    prefix = input("Discovery prefix [homeassistant]: ").strip() or "homeassistant"
    if not host or not port.isdecimal() or not 1 <= int(port) <= 65535 or not user or not password:
        raise InstallError("Incomplete MQTT configuration.")
    if not valid_topic(base) or not valid_topic(prefix):
        raise InstallError("Invalid MQTT topic.")
    from io import StringIO
    parser = configparser.ConfigParser(interpolation=None)
    parser["MQTT"] = dict(host=host, port=port, username=user, password=password,
                         base_topic=base, discovery_prefix=prefix)
    output = StringIO()
    parser.write(output)
    # Exclusive creation: never overwrite existing credentials.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(output.getvalue())
    verify_config(path)
    print(f"Created {path} (owner-only).")


def verify_payload(source, files):
    try:
        lines = (source / "SHA256SUMS").read_text().splitlines()
        entries = {}
        for line in lines:
            checksum, name = line.split("  ", 1)
            if not re.fullmatch(r"[a-f0-9]{64}", checksum) or name in entries:
                raise ValueError()
            entries[name] = checksum
    except (OSError, ValueError):
        raise InstallError("Invalid or missing SHA256SUMS. Use an intact release checkout.") from None
    prepared = {}
    for rel, target, mode in files:
        path = source / rel
        if not path.is_file() or path.is_symlink():
            raise InstallError(f"Missing payload: {rel}")
        data = path.read_bytes()
        if not data or hashlib.sha256(data).hexdigest() != entries.get(rel):
            raise InstallError(f"Checksum mismatch: {rel}")
        if rel.endswith(".py"):
            try:
                ast.parse(data, filename=rel)
            except SyntaxError as error:
                raise InstallError(f"Invalid Python source: {rel}") from error
        if rel.endswith(".service") and (b"[Unit]" not in data or b"[Service]" not in data
                                         or b"[Install]" not in data or b"ExecStart=" not in data):
            raise InstallError(f"Invalid unit file: {rel}")
        if rel.endswith("sony-bt"):
            subprocess.run(["/bin/bash", "-n"], input=data, check=True)
        prepared[str(target)] = (data, mode)
    return prepared


class Installer:
    def __init__(self, source=PI, root=Path("/"), run=subprocess.run, sleep=time.sleep):
        self.source = source
        self.root = root
        self.run = run
        self.sleep = sleep
        self.state_path = self.path(STATE)
        self.backups = self.state_path / "backups"

    def path(self, absolute):
        return self.root / str(absolute).lstrip("/")

    def state(self):
        path = self.state_path / "state.json"
        if not path.exists():
            return {"history": [], "pending": None}
        return json.loads(path.read_text())

    def save_state(self, value):
        atomic_write(self.state_path / "state.json", json.dumps(value).encode(), 0o600)

    @contextmanager
    def lock(self):
        secure_directory(self.state_path, 0o700)
        secure_directory(self.backups, 0o700)
        with open(self.state_path / "lock", "a", encoding="utf-8") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise InstallError("Another installer operation is running.") from None
            yield

    def systemctl(self, *args, check=True):
        result = self.run(["systemctl", *args], capture_output=True, text=True, timeout=60)
        if check and result.returncode:
            raise InstallError(f"systemctl {' '.join(args)} failed: {result.stderr.strip()[:500]}")
        return result

    def facts(self, unit):
        result = self.systemctl("show", "--no-pager",
                                "--property=LoadState,UnitFileState,ActiveState,SubState,FragmentPath", unit,
                                check=False)
        fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        load = fields.get("LoadState")
        if load == "not-found":
            return {"exists": False, "enabled": False, "active": False}
        if load != "loaded" or result.returncode:
            raise InstallError(f"{unit}: unexpected unit state {load!r}. If masked, unmask it explicitly and retry.")
        if fields.get("UnitFileState") not in ("enabled", "disabled"):
            raise InstallError(f"{unit}: unsupported enable state {fields.get('UnitFileState')!r}")
        if fields.get("FragmentPath") != str(UNITS / unit):
            raise InstallError(f"{unit}: unexpected unit file location; refusing to overwrite.")
        if fields.get("ActiveState") not in ("active", "inactive", "failed"):
            raise InstallError(f"{unit}: wait until the unit is not transitioning.")
        return {"exists": True, "enabled": fields["UnitFileState"] == "enabled",
                "active": fields["ActiveState"] == "active"}

    def preflight(self, fresh):
        verify_config(self.path(CONFIG))
        try:
            import dbus
            import paho.mqtt.client as mqtt
            from gi.repository import GLib
            if not hasattr(mqtt, "CallbackAPIVersion"):
                raise ImportError("Paho 2.x required")
        except ImportError:
            raise InstallError("Install python3-dbus python3-gi python3-paho-mqtt first.") from None
        secure_directory(self.path(LIB), 0o755)
        if fresh:
            for upstream in ("shairport-sync.service", "nqptp.service", "avahi-daemon.service",
                             "bluetooth.service", "bluealsa.service"):
                if self.systemctl("is-active", "--quiet", upstream, check=False).returncode:
                    raise InstallError(f"Start {upstream} first; see the fresh installation guide.")
            # A fresh install must never take over an existing controller or pairing helper.
            legacy = self.path(Path("/opt/sony-hifi"))
            if any((legacy / name).exists() for name in ("controller.py", "bluetooth-agent.py")):
                raise InstallError("Legacy installation detected. Use update without --fresh.")
            for _, target, _ in BASE_FILES:
                p = self.path(target)
                if p.exists() or p.is_symlink():
                    raise InstallError(f"Existing base file {target}; do not use --fresh.")
            for service in BASE_UNITS:
                if self.facts(service)["exists"]:
                    raise InstallError(f"Existing base service {service}; use update.")
        else:
            for service in BASE_UNITS:
                if not self.facts(service)["exists"]:
                    raise InstallError(f"Missing base service {service}; see fresh installation guide.")

    def snapshot(self, files, units):
        # Record the current files, permissions and service state before any modification.
        ident = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
        directory = self.backups / ident
        directory.mkdir(mode=0o700)
        metadata = {"files": {}, "units": {unit: self.facts(unit) for unit in units}}
        for index, target in enumerate(files):
            path = self.path(target)
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise InstallError(f"Refusing to overwrite non-regular file {target}")
            if not path.exists():
                metadata["files"][target] = None
                continue
            st = path.stat()
            data = path.read_bytes()
            if target.endswith(".service") and not data:
                raise InstallError(f"Empty unit {target}; repair/unmask explicitly before retry.")
            entry = {"file": str(index), "mode": stat.S_IMODE(st.st_mode),
                     "owner": [st.st_uid, st.st_gid], "sha256": hashlib.sha256(data).hexdigest()}
            atomic_write(directory / entry["file"], data, 0o600)
            metadata["files"][target] = entry
        atomic_write(directory / "metadata.json", json.dumps(metadata).encode(), 0o600)
        return ident

    def load_snapshot(self, ident):
        if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", ident):
            raise InstallError("Invalid backup ID")
        directory = self.backups / ident
        data = json.loads((directory / "metadata.json").read_text())
        if not set(data["units"]) <= {*ALL_UNITS, IR_UNIT} or not set(data["files"]) <= {str(t) for _, t, _ in ALL_FILES + IR_FILES}:
            raise InstallError("Unexpected backup target")
        prepared = {}
        for target, entry in data["files"].items():
            if entry is None:
                prepared[target] = None
                continue
            if not re.fullmatch(r"[0-9]+", entry["file"]):
                raise InstallError("Invalid backup filename")
            content = (directory / entry["file"]).read_bytes()
            if hashlib.sha256(content).hexdigest() != entry["sha256"]:
                raise InstallError(f"Backup checksum mismatch: {target}")
            prepared[target] = (content, entry["mode"], entry["owner"])
        return data["units"], prepared

    def stop_units(self, units):
        for unit in reversed(tuple(units)):
            result = self.systemctl("stop", unit, check=False)
            if result.returncode and not self.systemctl("is-active", "--quiet", unit, check=False).returncode:
                raise InstallError(f"Could not stop {unit}")

    def verify_running(self, units):
        if units:
            self.sleep(5)
        for unit in units:
            if self.systemctl("is-active", "--quiet", unit, check=False).returncode:
                raise InstallError(f"{unit} is not running. Inspect journalctl -u {unit}.")

    def apply(self, prepared, units):
        self.stop_units(units)
        for target, (content, mode) in prepared.items():
            atomic_write(self.path(target), content, mode, (os.geteuid(), os.getegid()))
        self.systemctl("daemon-reload")
        for unit in units:
            self.systemctl("enable", unit)
            self.systemctl("start", unit)
        self.verify_running(units)

    def restore(self, ident):
        units, files = self.load_snapshot(ident)
        self.stop_units(units)
        for unit in units:
            result = self.systemctl("is-enabled", unit, check=False)
            if result.stdout.strip() == "enabled":
                self.systemctl("disable", unit)
        for target, entry in files.items():
            path = self.path(target)
            if entry is None:
                if path.is_symlink() or (path.exists() and not path.is_file()):
                    raise InstallError(f"Unsafe rollback target: {target}")
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, *entry)
        self.systemctl("daemon-reload")
        for unit, previous in units.items():
            if previous["enabled"]:
                self.systemctl("enable", unit)
            if previous["active"]:
                self.systemctl("start", unit)
        self.verify_running([unit for unit in units if units[unit]["active"]])

    def install(self, fresh=False, update=False, dry_run=False, with_ir=False):
        with self.lock():
            state = self.state()
            if state["pending"]:
                raise InstallError("Unfinished operation found; run rollback before installing again.")
            files = ALL_FILES if fresh else BRIDGE_FILES
            units = ALL_UNITS if fresh else BRIDGE_UNITS
            if with_ir:
                files += IR_FILES
                units += (IR_UNIT,)
            prepared = verify_payload(self.source, files)
            self.preflight(fresh)
            if with_ir:
                check = self.run([sys.executable, str(self.source / "ir_bridge.py"), "check"],
                                 capture_output=True, text=True, timeout=10)
                if check.returncode:
                    raise InstallError("IR hardware is not configured or available. Set up IR first; audio services unchanged.")

            for unit in units:
                facts = self.facts(unit)
                if update and not facts["exists"] and unit not in (DEVICE_UNIT, IR_UNIT):
                    raise InstallError(f"Missing {unit}; use install to repair.")
            print("Will manage:", ", ".join(units))
            if dry_run:
                print("Dry run: no managed files or services changed.")
                return
            backup = self.snapshot(prepared, units)
            state["pending"] = backup
            self.save_state(state)
            print(f"Backup: {backup}", flush=True)
            try:
                self.apply(prepared, units)
            except (Exception, KeyboardInterrupt):
                print("Installation failed; restoring previous files and service states.", file=sys.stderr)
                self.restore(backup)
                state["pending"] = None
                self.save_state(state)
                raise
            state["history"].append(backup)
            state["pending"] = None
            self.save_state(state)
            print("Installation successful. Check real MQTT data in Home Assistant.")

    def rollback(self):
        with self.lock():
            state = self.state()
            if state["pending"]:
                backup = state["pending"]
                self.restore(backup)
                state["pending"] = None
            elif state["history"]:
                backup = state["history"][-1]
                units, files = self.load_snapshot(backup)
                rescue = self.snapshot(files, units)
                state["pending"] = rescue
                self.save_state(state)
                try:
                    self.restore(backup)
                except (Exception, KeyboardInterrupt):
                    print("Rollback failed; restoring pre-rollback state.", file=sys.stderr)
                    self.restore(rescue)
                    state["pending"] = None
                    self.save_state(state)
                    raise
                state["history"].pop()
                state["pending"] = None
            else:
                raise InstallError("No previous installation backup found.")
            self.save_state(state)
            print(f"Restored {backup}. Check Home Assistant after rollback.")

    def status(self):
        for unit in ("shairport-sync.service", "nqptp.service", "avahi-daemon.service",
                     "bluetooth.service", "bluealsa.service", *ALL_UNITS):
            status = self.systemctl("is-active", unit, check=False).stdout.strip() or "unknown"
            print(f"{unit:37} {status}")
        ir_status = self.systemctl("is-active", IR_UNIT, check=False).stdout.strip() or "unknown"
        print(f"{IR_UNIT:37} {ir_status} (optional)")
        state = self.state()
        print("Latest rollback:", state["history"][-1] if state["history"] else "none")
        print("Pending recovery:", state["pending"] or "none")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("configure", "install", "update", "rollback", "status"))
    parser.add_argument("--fresh", action="store_true", help="Install base controller and pairing on a new Pi only")
    parser.add_argument("--dry-run", action="store_true", help="Validate first; do not change services or code")
    parser.add_argument("--with-ir", action="store_true", help="Explicitly install/update configured optional IR hardware")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Use sudo /usr/bin/python3 pi/install.py ...")
    if args.fresh and args.command != "install":
        parser.error("--fresh is only valid for install")
    if args.with_ir and args.command not in ("install", "update"):
        parser.error("--with-ir is only valid for install/update")
    if args.dry_run and args.command not in ("install", "update"):
        parser.error("--dry-run is only valid for install/update")
    os.umask(0o077)
    installer = Installer()
    try:
        if args.command == "configure":
            configure()
        elif args.command in ("install", "update"):
            installer.install(args.fresh, args.command == "update", args.dry_run, args.with_ir)
        elif args.command == "rollback":
            installer.rollback()
        else:
            installer.status()
    except (InstallError, OSError, subprocess.SubprocessError, ValueError, KeyboardInterrupt) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
