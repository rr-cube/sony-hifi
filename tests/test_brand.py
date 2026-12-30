"""Validate the packaged Marketplace icon without adding an image dependency."""
import struct
from pathlib import Path
import unittest


class BrandTests(unittest.TestCase):
    def test_marketplace_icon_sizes(self):
        brand = Path(__file__).parents[1] / "custom_components" / "sony_hifi" / "brand"
        for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
            with self.subTest(name=name):
                data = (brand / name).read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(data[12:16], b"IHDR")
                self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))
