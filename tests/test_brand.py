"""Tests for bundled Home Assistant brand assets."""

import struct
from pathlib import Path
from unittest import TestCase

BRAND_DIR = Path(__file__).parents[1] / "custom_components" / "drone_met" / "brand"


def _png_dimensions(path: Path) -> tuple[int, int]:
    """Read PNG dimensions without an image-library dependency."""
    header = path.read_bytes()[:24]
    if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError(f"Not a valid PNG: {path}")
    return struct.unpack(">II", header[16:24])


class BrandAssetTests(TestCase):
    """Verify the image names and dimensions consumed by Home Assistant."""

    def test_icon_dimensions(self) -> None:
        """Provide normal and high-density square integration icons."""
        self.assertEqual(_png_dimensions(BRAND_DIR / "icon.png"), (256, 256))
        self.assertEqual(_png_dimensions(BRAND_DIR / "icon@2x.png"), (512, 512))
