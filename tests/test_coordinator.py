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

    def test_local_pause_survives_inactive_and_preserves_metadata(self):
        self.stream.update("active", b"1")
        self.stream.update("playing", b"1")
        self.stream.update("title", b"Test track")
        self.stream.update("cover", b"\xff\xd8\xfftest")
        self.stream.request_pause()
        self.assertEqual(self.stream.state, "playing")
        # Duplicate playing events can precede the pause acknowledgement.
        self.stream.update("playing", b"1")
        self.assertTrue(self.stream.pause_requested)
        self.stream.update("playing", b"0")
        self.stream.update("active", b"0")
        self.assertEqual(self.stream.state, "paused")
        self.assertTrue(self.stream.session_available)
        self.assertTrue(self.stream.held_pause)
        self.assertEqual(self.stream.title, "Test track")
        self.assertIsNotNone(self.stream.cover_hash)
        self.assertFalse(self.stream.update("active", b"0"))
        self.stream.update("playing", b"1")
        self.assertEqual(self.stream.state, "playing")
        self.assertFalse(self.stream.pause_requested)
        self.stream.update("active", b"0")
        self.assertEqual(self.stream.state, "idle")
        self.assertIsNone(self.stream.title)

    def test_pause_hold_expires_and_clears_inactive_session(self):
        self.stream.update("active", b"1")
        self.stream.update("playing", b"1")
        self.stream.request_pause()
        # Inactive can arrive even if the playing=0 message was missed.
        self.stream.update("active", b"0")
        self.assertEqual(self.stream.state, "paused")
        self.assertTrue(self.stream.release_pause())
        self.assertEqual(self.stream.state, "idle")
        self.assertFalse(self.stream.session_available)
        self.assertFalse(self.stream.release_pause())

    def test_release_while_active_keeps_observed_state(self):
        self.stream.update("active", b"1")
        self.stream.update("playing", b"1")
        self.stream.request_pause()
        self.stream.update("playing", b"0")
        self.stream.release_pause()
        self.assertEqual(self.stream.state, "paused")
        self.assertFalse(self.stream.held_pause)
        self.stream.update("active", b"0")
        self.assertEqual(self.stream.state, "idle")

    def test_unrequested_pause_or_disconnect_still_becomes_idle(self):
        self.stream.update("active", b"1")
        self.stream.update("playing", b"1")
        self.stream.update("playing", b"0")
        self.stream.update("active", b"0")
        self.assertEqual(self.stream.state, "idle")
        self.assertFalse(self.stream.session_available)

    def test_provisional_pause_is_immediate_without_changing_observed_playing(self):
        self.stream.update("active", b"1")
        self.stream.update("playing", b"1")
        self.stream.request_pause()
        self.assertTrue(self.stream.mark_pause_sent())
        self.assertEqual(self.stream.state, "paused")
        self.assertTrue(self.stream.playing)
        self.assertTrue(self.stream.pause_pending)
        self.assertFalse(self.stream.held_pause)
        self.stream.update("playing", b"1")  # repeated/stale report
        self.assertTrue(self.stream.pause_pending)
        self.stream.update("playing", b"0")
        self.assertFalse(self.stream.pause_pending)
        self.assertTrue(self.stream.held_pause)
        self.assertEqual(self.stream.state, "paused")

    def test_provisional_pause_reverts_if_no_acknowledgement(self):
        self.stream.update("playing", b"1")
        self.stream.request_pause()
        self.stream.mark_pause_sent()
        self.stream.release_pause()
        self.assertEqual(self.stream.state, "playing")
        self.assertFalse(self.stream.pause_pending)
        self.assertFalse(self.stream.pause_requested)

    def test_pause_confirmed_during_publish_needs_no_provisional_state(self):
        self.stream.update("active", b"1")
        self.stream.update("playing", b"1")
        self.stream.request_pause()
        self.stream.update("active", b"0")
        self.assertFalse(self.stream.mark_pause_sent())
        self.assertEqual(self.stream.state, "paused")
        self.assertTrue(self.stream.held_pause)

    def test_clear_removes_pause_hold(self):
        self.stream.update("playing", b"1")
        self.stream.request_pause()
        self.stream.update("active", b"0")
        self.stream.clear()
        self.assertIsNone(self.stream.state)
        self.assertFalse(self.stream.pause_requested)
        self.assertFalse(self.stream.session_available)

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
