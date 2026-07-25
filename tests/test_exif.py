"""EXIF parser tests, run against hand-assembled JPEG bytes."""

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from suncalc200.exif import ExifError, read_frame  # noqa: E402


def _rational(num, den=1):
    return struct.pack(">II", num, den)


def build_exif_jpeg(path, *, lat=(61, 30, 26), lat_ref=b"N",
                    lon=(25, 40, 26), lon_ref=b"E",
                    bearing=305.0, bearing_ref=b"M",
                    dt=b"2026:05:05 12:52:00"):
    """Assemble a tiny but structurally valid JPEG carrying GPS + Exif IFDs."""
    ifd0_off = 8
    ifd0_size = 2 + 2 * 12 + 4
    exif_off = ifd0_off + ifd0_size
    exif_size = 2 + 1 * 12 + 4
    gps_off = exif_off + exif_size
    gps_size = 2 + 6 * 12 + 4
    data_off = gps_off + gps_size

    dt_field = dt.ljust(20, b"\x00")[:20]
    dt_off = data_off
    lat_off = dt_off + 20
    lon_off = lat_off + 24
    dir_off = lon_off + 24

    def entry(tag, typ, count, payload):
        assert len(payload) == 4
        return struct.pack(">HHI", tag, typ, count) + payload

    ifd0 = struct.pack(">H", 2)
    ifd0 += entry(0x8769, 4, 1, struct.pack(">I", exif_off))
    ifd0 += entry(0x8825, 4, 1, struct.pack(">I", gps_off))
    ifd0 += struct.pack(">I", 0)

    exif_ifd = struct.pack(">H", 1)
    exif_ifd += entry(0x9003, 2, 20, struct.pack(">I", dt_off))
    exif_ifd += struct.pack(">I", 0)

    gps_ifd = struct.pack(">H", 6)
    gps_ifd += entry(0x0001, 2, 2, lat_ref + b"\x00\x00\x00")[:12]
    gps_ifd += entry(0x0002, 5, 3, struct.pack(">I", lat_off))
    gps_ifd += entry(0x0003, 2, 2, lon_ref + b"\x00\x00\x00")[:12]
    gps_ifd += entry(0x0004, 5, 3, struct.pack(">I", lon_off))
    gps_ifd += entry(0x0010, 2, 2, bearing_ref + b"\x00\x00\x00")[:12]
    gps_ifd += entry(0x0011, 5, 1, struct.pack(">I", dir_off))
    gps_ifd += struct.pack(">I", 0)

    data = dt_field
    data += b"".join(_rational(v) for v in lat)
    data += b"".join(_rational(v) for v in lon)
    data += _rational(int(bearing * 100), 100)

    tiff = b"MM\x00\x2a" + struct.pack(">I", ifd0_off) + ifd0 + exif_ifd + gps_ifd + data
    app1 = b"Exif\x00\x00" + tiff
    jpeg = b"\xff\xd8"
    jpeg += b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
    jpeg += b"\xff\xda\x00\x02"  # start of scan, then "image data"
    jpeg += b"\x00" * 8 + b"\xff\xd9"
    Path(path).write_bytes(jpeg)
    return path


class TestExifParsing(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp"
        self.tmp.mkdir(exist_ok=True)

    def tearDown(self):
        for f in self.tmp.glob("*"):
            f.unlink()
        self.tmp.rmdir()

    def test_reads_position_bearing_and_time(self):
        p = build_exif_jpeg(self.tmp / "full.jpg")
        frame = read_frame(str(p))
        self.assertAlmostEqual(frame.lat, 61 + 30 / 60 + 26 / 3600, places=5)
        self.assertAlmostEqual(frame.lon, 25 + 40 / 60 + 26 / 3600, places=5)
        self.assertAlmostEqual(frame.bearing, 305.0, places=3)
        self.assertEqual(frame.bearing_ref, "M")
        self.assertEqual(frame.shot_at.year, 2026)
        self.assertEqual(frame.shot_at.hour, 12)
        self.assertFalse(frame.is_bare)

    def test_southern_and_western_hemisphere_are_signed(self):
        p = build_exif_jpeg(self.tmp / "sw.jpg", lat_ref=b"S", lon_ref=b"W")
        frame = read_frame(str(p))
        self.assertLess(frame.lat, 0)
        self.assertLess(frame.lon, 0)

    def test_bare_jpeg_reports_is_bare_rather_than_raising(self):
        p = self.tmp / "bare.jpg"
        p.write_bytes(b"\xff\xd8" + b"\xff\xda\x00\x02" + b"\x00" * 4 + b"\xff\xd9")
        frame = read_frame(str(p))
        self.assertTrue(frame.is_bare)
        self.assertIsNone(frame.lat)
        self.assertIsNone(frame.bearing)

    def test_non_jpeg_raises(self):
        p = self.tmp / "nope.jpg"
        p.write_bytes(b"this is not a jpeg")
        with self.assertRaises(ExifError):
            read_frame(str(p))


if __name__ == "__main__":
    unittest.main()
