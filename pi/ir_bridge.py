#!/usr/bin/env python3
"""Opt-in Sony SIRC learning, verification and MQTT transmission.

No factory codes are assumed; only locally captured, physically verified commands
are exposed. The bridge never claims to know the amplifier's physical state.
"""
import argparse
import configparser
from contextlib import contextmanager
import fcntl
import json
import logging
import os
from pathlib import Path
from queue import Empty, Full, Queue
import re
import secrets
import signal
import stat
import subprocess
import tempfile
from threading import Event
from time import monotonic, time

LOG = logging.getLogger("sony-hifi-ir")
STATE = Path("/var/lib/sony-hifi-ir")
CONFIG = STATE / "config.json"
MQTT_CONFIG = Path("/etc/sony-hifi-mqtt.conf")
SYSFS = Path("/sys/class/lirc")
IR_CTL = "/usr/bin/ir-ctl"
ACTIONS = ("power_toggle", "volume_up", "volume_down", "mute", "function",
           "md", "cd", "tape", "tuner", "play", "pause", "stop", "next", "previous")
TOKEN = re.compile(r"[0-9a-f]{24}\Z")
LIRC_NAME = re.compile(r"lirc[0-9]+\Z")
# Linux lirc.h, generic ioctl encoding on Raspberry Pi arm/arm64.
GET_FEATURES = 0x80046900
CAN_SEND_PULSE = 0x00000002
CAN_SET_SEND_CARRIER = 0x00000100
CAN_REC_MODE2 = 0x00040000
CARRIER = 40000
HEARTBEAT = 15
MIN_INTERVAL = 0.5

class IRError(RuntimeError):
    pass

def token():
    return secrets.token_hex(12)

def check_owner(path, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
        raise IRError(f"Unsafe owner or permissions: {path}")

@contextmanager
def locked(blocking=False, create=False):
    if create:
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_owner(STATE, directory=True)
    fd = os.open(STATE / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
            raise IRError("Unsafe IR lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            raise IRError("IR learning or transmission in progress") from None
        yield
    finally:
        os.close(fd)

def valid_bits(bits):
    return isinstance(bits, str) and len(bits) in (12, 15, 20) and set(bits) <= {"0", "1"}

def valid_identity(value):
    return isinstance(value, str) and value.startswith("/sys/devices/") and len(value) < 512 and value.isprintable()

def validate_config(data):
    if not isinstance(data, dict) or set(data) != {"version", "tx", "rx", "actions"} or type(data["version"]) is not int or data["version"] != 1:
        raise IRError("Invalid IR configuration")
    if not valid_identity(data["tx"]) or not valid_identity(data["rx"]) or data["tx"] == data["rx"]:
        raise IRError("Invalid transmitter/receiver identities")
    actions = data["actions"]
    if not isinstance(actions, dict) or not set(actions) <= set(ACTIONS):
        raise IRError("Invalid action map")
    for value in actions.values():
        if (not isinstance(value, dict) or set(value) != {"bits", "verified"}
                or not valid_bits(value["bits"]) or type(value["verified"]) is not bool):
            raise IRError("Invalid learned command")
    return data

def load_config():
    check_owner(STATE, directory=True)
    check_owner(CONFIG)
    if CONFIG.stat().st_size > 8192:
        raise IRError("Oversize IR configuration")
    return validate_config(json.loads(CONFIG.read_text()))

def save_config(data):
    validate_config(data)
    if CONFIG.exists() or CONFIG.is_symlink():
        check_owner(CONFIG)
    fd, filename = tempfile.mkstemp(prefix=".ir-", dir=STATE)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(filename, CONFIG)
        directory = os.open(STATE, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(filename):
            os.unlink(filename)

def identity(device):
    path = Path(device)
    if path.parent != Path("/dev") or not LIRC_NAME.fullmatch(path.name):
        raise IRError("Select a /dev/lircN device")
    if not stat.S_ISCHR(path.stat().st_mode):
        raise IRError("Not an IR character device")
    resolved = str((SYSFS / path.name).resolve(strict=True))
    # Stable physical parent, not the rc/lirc numbers that can change after boot.
    match = re.fullmatch(r"(/sys/devices/.+)/rc/rc[0-9]+/lirc[0-9]+", resolved)
    if not match:
        raise IRError("Could not identify the physical IR device in sysfs")
    return match.group(1)

def features(device):
    fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        return int.from_bytes(fcntl.ioctl(fd, GET_FEATURES, bytes(4)), byteorder="little")
    finally:
        os.close(fd)

def check_device(device, transmit):
    physical = identity(device)
    required = CAN_SEND_PULSE | CAN_SET_SEND_CARRIER if transmit else CAN_REC_MODE2
    if features(device) & required != required:
        raise IRError(f"{device} lacks required {'TX' if transmit else 'RX'} capability")
    return physical

def resolve_device(physical, transmit):
    matches = []
    for node in SYSFS.glob("lirc*"):
        device = "/dev/" + node.name
        try:
            if identity(device) == physical:
                matches.append(device)
        except (IRError, OSError):
            continue
    if len(matches) != 1:
        raise IRError("Configured IR device is unavailable or ambiguous")
    if check_device(matches[0], transmit) != physical:
        raise IRError("IR device changed")
    return matches[0]

def decode_capture(raw):
    """Accept only a single well-formed 12/15/20-bit Sony SIRC frame."""
    if not isinstance(raw, str) or len(raw) > 32768:
        raise IRError("Invalid capture")
    frames, items = [], []
    def finish():
        if not items:
            return
        if items[-1][0] == "space":
            if not 350 <= items[-1][1] <= 850:
                raise IRError("Unexpected trailing space")
            items.pop()
        if not items or items[0][0] != "pulse" or not 1800 <= items[0][1] <= 3000 or len(items) not in (25, 31, 41):
            raise IRError("Not a supported Sony SIRC frame")
        bits = []
        for space, pulse in zip(items[1::2], items[2::2], strict=True):
            if space[0] != "space" or not 350 <= space[1] <= 850 or pulse[0] != "pulse":
                raise IRError("Malformed Sony SIRC frame")
            if 350 <= pulse[1] <= 850:
                bits.append("0")
            elif 900 <= pulse[1] <= 1500:
                bits.append("1")
            else:
                raise IRError("Unrecognized SIRC pulse")
        frames.append("".join(bits))
        items.clear()
        if len(frames) > 12:
            raise IRError("Hold the remote button only briefly")
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.fullmatch(r"(pulse|space|timeout|carrier) ([0-9]{1,9})", line)
        if not match:
            raise IRError("Unexpected IR capture format")
        kind, value = match.group(1), int(match.group(2))
        if kind == "carrier":
            if not 36000 <= value <= 44000:
                raise IRError("Carrier does not match Sony SIRC")
            continue
        if not items and kind in ("space", "timeout"):
            continue
        if kind == "timeout" or (kind == "space" and value > 3000):
            finish()
            if kind == "timeout" or value > 19000:
                break
            continue
        items.append((kind, value))
    finish()
    if not frames or len(set(frames)) != 1:
        raise IRError("Missing or conflicting SIRC frames")
    return frames[0]

def waveform(bits):
    """Normalize captured bits, repeat the same frame at 45 ms start-to-start."""
    if not valid_bits(bits):
        raise IRError("Invalid SIRC bits")
    frame = [2400]
    for bit in bits:
        frame.extend((600, 1200 if bit == "1" else 600))
    gap = 45000 - sum(frame)
    if gap < 6000:
        raise IRError("IR frame exceeds permitted duration")
    durations = frame + [gap] + frame + [gap] + frame
    return "carrier 40000\n" + "".join(f"{'pulse' if i % 2 == 0 else 'space'} {n}\n" for i, n in enumerate(durations))

def capture(device):
    started = subprocess.run([IR_CTL, "--device=" + device, "--receive", "--oneshot", "--mode2"],
                             capture_output=True, text=True, timeout=15, check=True)
    return decode_capture(started.stdout)

def transmit(device, bits):
    # Fixed, bounded local waveform (no shell, no user/MQTT-supplied raw data).
    with tempfile.NamedTemporaryFile(mode="w", prefix="sony-ir-", encoding="ascii") as stream:
        stream.write(waveform(bits))
        stream.flush()
        subprocess.run([IR_CTL, "--device=" + device, "--send=" + stream.name],
                       capture_output=True, timeout=3, check=True)

def published_actions(cfg):
    return sorted(k for k, value in cfg["actions"].items() if value["verified"])

def parse_request(payload, now):
    if not isinstance(payload, (str, bytes)) or len(payload) > 512:
        return None
    try:
        data = json.loads(payload)
        if not isinstance(data, dict) or set(data) != {"action", "session", "request_id", "issued_at"}:
            return None
        action, session, request_id, issued = (data[key] for key in ("action", "session", "request_id", "issued_at"))
        if not isinstance(action, str) or action not in ACTIONS:
            return None
        if not all(isinstance(v, str) and TOKEN.fullmatch(v) for v in (session, request_id)):
            return None
        if type(issued) not in (float, int) or not -1 <= now - issued <= 3:
            return None
        return action, session, request_id
    except (ValueError, TypeError, RecursionError, OverflowError):
        return None

class Gate:
    def __init__(self):
        self.reset()
        self.last = float("-inf")

    def reset(self):
        self.session = token()
        self.seen = set()

    def authorize(self, command, cfg, now):
        action, session, request = command
        if session != self.session or request in self.seen or action not in published_actions(cfg):
            return False
        # Session reset rather than allowing duplicate IDs to recur.
        if len(self.seen) >= 512:
            self.reset()
            return False
        self.seen.add(request)
        if now - self.last < MIN_INTERVAL:
            return False
        self.last = now
        return True

def serve():
    import paho.mqtt.client as mqtt
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    check_owner(MQTT_CONFIG)
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(MQTT_CONFIG)
    cfg = parser["MQTT"]
    base = cfg["base_topic"].rstrip("/") + "/ir"
    state, availability, set_topic = (f"{base}/{s}" for s in ("state", "availability", "set"))
    stop, reconnect = Event(), Event()
    commands = Queue(maxsize=4)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{cfg['base_topic']}-ir")
    client.username_pw_set(cfg["username"], cfg["password"])
    client.will_set(availability, "offline", qos=1, retain=True)
    def on_connect(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            reconnect.set()
            client.subscribe(set_topic, qos=0)
    def on_message(client, userdata, message):
        if message.topic != set_topic or message.retain:
            return
        command = parse_request(message.payload, time())
        if command:
            try:
                commands.put_nowait((command, monotonic()))
            except Full:
                pass
    client.on_connect, client.on_message = on_connect, on_message
    client.connect_async(cfg["host"], int(cfg["port"]), 60)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.loop_start()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    gate = Gate()
    previous = None
    last_sent = 0
    last_session = None
    online = False
    try:
        while not stop.is_set():
            force = reconnect.is_set()
            if force:
                reconnect.clear()
                gate.reset()
                previous = None
                online = False
            if not client.is_connected():
                if online:
                    gate.reset()
                online = False
                stop.wait(0.25)
                continue
            try:
                with locked():
                    config = load_config()
                    device = resolve_device(config["tx"], True)
                    if config != previous:
                        gate.reset()
                    previous = config
                    for _ in range(4):
                        try:
                            command, arrived = commands.get_nowait()
                        except Empty:
                            break
                        if (not client.is_connected() or reconnect.is_set() or monotonic() - arrived > 2
                                or not gate.authorize(command, config, monotonic())):
                            continue
                        transmit(device, config["actions"][command[0]]["bits"])
                        LOG.info("IR command transmitted: %s (device state unknown)", command[0])
                    now = monotonic()
                    public = {"version":1, "timestamp":time(), "session":gate.session,
                              "actions":published_actions(config)}
                    # Send immediately on a new session, config change or heartbeat.
                    if force or not online or last_session != gate.session or now - last_sent >= HEARTBEAT:
                        client.publish(state, json.dumps(public), qos=1, retain=True)
                        client.publish(availability, "online", qos=1, retain=True)
                        last_sent, last_session = now, gate.session
                        online = True
            except (IRError, OSError, ValueError, subprocess.SubprocessError):
                if online or force:
                    LOG.warning("IR unavailable or transmission failed; no automatic retry")
                    client.publish(availability, "offline", qos=1, retain=True)
                previous = None
                online = False
                gate.reset()
                # Drop commands queued before/while local learning or on errors.
                while True:
                    try:
                        commands.get_nowait()
                    except Empty:
                        break
            stop.wait(0.25)
    finally:
        if client.is_connected():
            try:
                client.publish(availability, "offline", qos=1, retain=True).wait_for_publish(timeout=2)
            except RuntimeError:
                pass
        client.disconnect()
        client.loop_stop()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    setup = sub.add_parser("configure")
    setup.add_argument("--tx", required=True)
    setup.add_argument("--rx", required=True)
    learn = sub.add_parser("learn")
    learn.add_argument("action", choices=ACTIONS)
    learn.add_argument("--replace", action="store_true")
    test = sub.add_parser("test")
    test.add_argument("action", choices=ACTIONS)
    forget = sub.add_parser("forget")
    forget.add_argument("action", choices=ACTIONS)
    for name in ("list", "check", "serve"):
        sub.add_parser(name)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Use sudo")
    os.umask(0o077)
    try:
        if args.command == "serve":
            serve()
            return 0
        with locked(create=args.command == "configure"):
            if args.command == "configure":
                if CONFIG.exists() or CONFIG.is_symlink():
                    raise IRError("IR already configured; no files changed")
                save_config({"version":1, "tx":check_device(args.tx, True),
                             "rx":check_device(args.rx, False), "actions":{}})
                print("IR hardware configured; no commands learned or transmitted.")
                return 0
            cfg = load_config()
            if args.command == "check":
                if not Path(IR_CTL).is_file():
                    raise IRError("Install ir-keytable / v4l-utils first")
                print("Transmitter:", resolve_device(cfg["tx"], True))
                return 0
            if args.command == "list":
                for action, value in sorted(cfg["actions"].items()):
                    print(f"{action:16} {'verified' if value['verified'] else 'unverified'}")
                return 0
            if args.command == "forget":
                if args.action in cfg["actions"]:
                    del cfg["actions"][args.action]
                    save_config(cfg)
                return 0
            if args.command == "learn":
                if args.action in cfg["actions"] and not args.replace:
                    raise IRError("Already learned; use --replace explicitly")
                receiver = resolve_device(cfg["rx"], False)
                samples = []
                for i in (1, 2):
                    input(f"Capture {i}/2: press Enter, then briefly press {args.action} on the original remote: ")
                    samples.append(capture(receiver))
                if samples[0] != samples[1]:
                    raise IRError("Captures differ; nothing saved")
                cfg["actions"][args.action] = {"bits":samples[0], "verified":False}
                save_config(cfg)
                print("Learned but NOT enabled for MQTT. Run test and verify the actual device response.")
                return 0
            if args.action not in cfg["actions"]:
                raise IRError("Learn this command first")
            cfg["actions"][args.action]["verified"] = False
            save_config(cfg)
            input(f"Set safe volume, point emitter at the Sony, then Enter to transmit {args.action} once: ")
            transmit(resolve_device(cfg["tx"], True), cfg["actions"][args.action]["bits"])
            verified = input("Did the stereo perform exactly the intended action? Type VERIFIED to enable MQTT: ") == "VERIFIED"
            cfg["actions"][args.action]["verified"] = verified
            save_config(cfg)
            print("Enabled for MQTT." if verified else "Not enabled for MQTT.")
        return 0
    except (IRError, OSError, ValueError, subprocess.SubprocessError, EOFError, KeyboardInterrupt) as error:
        print(f"IR error: {error}", file=__import__("sys").stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
