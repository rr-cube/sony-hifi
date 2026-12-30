"""Replay the observed protocol without requiring Home Assistant or a broker."""
import importlib.util
from pathlib import Path
import sys
import unittest

path = Path(__file__).parents[1] / "custom_components/sony_hifi/coordinator.py"
spec = importlib.util.spec_from_file_location("sony_state", path)
state_module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = state_module
spec.loader.exec_module(state_module)
AirPlayState = state_module.AirPlayState


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.stream = AirPlayState()

    def test_disconnect_resume_and_new_session(self):
        self.assertIsNone(self.stream.state)
        self.stream.update("active", b"1")
        self.stream.update("playing", b"1")
        self.stream.update("title", b"Test track")
        self.assertEqual(self.stream.state, "playing")
        self.stream.update("playing", b"0")
        self.assertEqual(self.stream.state, "paused")
        self.stream.update("playing", b"1")
        self.assertEqual(self.stream.state, "playing")
        self.stream.update("active", b"0")
        self.assertEqual(self.stream.state, "idle")
        self.assertIsNone(self.stream.title)
        self.assertFalse(self.stream.session_available)
        self.stream.update("active", b"1")
        self.stream.update("playing", b"1")
        self.assertEqual(self.stream.state, "playing")

    def test_playing_before_active(self):
        self.stream.update("playing", b"1")
        self.assertEqual(self.stream.state, "playing")
        self.assertTrue(self.stream.session_available)

    def test_volume_and_bad_inputs(self):
        self.stream.update("volume", b"-14.62,-27.81,-96.30,0.00")
        self.assertAlmostEqual(self.stream.volume, 0.5126667)
        self.assertEqual(state_module.parse_volume("-144"), 0.0)
        self.assertEqual(state_module.parse_volume("0"), 1.0)
        self.assertIsNone(state_module.parse_volume("nan"))
        self.assertIsNone(state_module.parse_volume("bad"))
        self.assertFalse(self.stream.update("playing", b"invalid"))
        self.assertFalse(self.stream.update("title", b"\xff"))
        self.assertFalse(self.stream.update("remote", b"pause"))

    def test_cover(self):
        cover = b"\xff\xd8\xfftest"
        self.assertTrue(self.stream.update("cover", cover))
        self.assertEqual(self.stream.cover_type, "image/jpeg")
        self.assertFalse(self.stream.update("cover", cover))
        self.assertFalse(self.stream.update("cover", b"<svg></svg>"))
        self.assertFalse(self.stream.update("cover", b"x" * (5 * 1024 * 1024 + 1)))
        self.stream.update("active", b"0")
        self.assertIsNone(self.stream.cover_hash)

    def test_topic_validation(self):
        normalize = state_module.normalize_base_topic
        self.assertEqual(normalize(" sony-hifi/ "), "sony-hifi")
        self.assertEqual(normalize("room/hifi"), "room/hifi")
        for topic in ["", "/", "$SYS", "a/#", "a/+", "a//b", "a\x00b"]:
            self.assertIsNone(normalize(topic))

    def test_duplicate_and_empty_metadata(self):
        self.assertTrue(self.stream.update("title", b"Test"))
        self.assertFalse(self.stream.update("title", b"Test"))
        self.assertTrue(self.stream.update("title", b"--"))
        self.assertIsNone(self.stream.title)


if __name__ == "__main__":
    unittest.main()
