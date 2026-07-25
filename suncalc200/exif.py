"""
Minimal, dependency-free EXIF reader for Artemis Director's Viewfinder exports.

Only the tags that matter for a 200-degree rule check are decoded:

    GPSLatitude / GPSLongitude      -> where the camera stood
    GPSImgDirection + ...Ref        -> the Primary Shooting Axis (M or T)
    DateTimeOriginal                -> when it was scouted (NOT the shoot day)
    Make / Model / FocalLength      -> provenance, shown so a bad read is visible

Artemis writes all of these when the file is copied off the device intact.
They are routinely stripped by messaging apps, share sheets and any pipeline
that re-encodes or downscales the JPEG -- see `ArtemisFrame.is_bare`.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from datetime import datetime
from typing import Any

# TIFF field type -> bytes per component
_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}

_EXIF_IFD_POINTER = 0x8769
_GPS_IFD_POINTER = 0x8825

# tag numbers we care about, per IFD
_IFD0 = {0x010F: "make", 0x0110: "model", 0x0131: "software"}
_EXIF = {0x9003: "datetime_original", 0x920A: "focal_length", 0xA405: "focal_length_35mm"}
_GPS = {
    0x0001: "lat_ref",
    0x0002: "lat",
    0x0003: "lon_ref",
    0x0004: "lon",
    0x0010: "img_direction_ref",
    0x0011: "img_direction",
    0x001D: "gps_datestamp",
}


class ExifError(Exception):
    """Raised when a file is not a readable JPEG."""


@dataclass
class ArtemisFrame:
    """Everything we could recover from one exported frame."""

    path: str
    lat: float | None = None
    lon: float | None = None
    bearing: float | None = None
    bearing_ref: str | None = None  # "M" (magnetic), "T" (true), or None
    shot_at: datetime | None = None
    make: str | None = None
    model: str | None = None
    software: str | None = None
    focal_length: float | None = None

    @property
    def has_position(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def has_bearing(self) -> bool:
        return self.bearing is not None

    @property
    def is_bare(self) -> bool:
        """True when the file carries neither a position nor a bearing.

        This is the common case for frames that travelled through a chat app,
        an iOS share sheet, or any resize step. It is not evidence that Artemis
        failed to write the tags -- only that this copy no longer has them.
        """
        return not self.has_position and not self.has_bearing


def _segments(data: bytes):
    """Yield (marker, payload) for each JPEG marker segment before the scan."""
    if data[:2] != b"\xff\xd8":
        raise ExifError("not a JPEG (missing SOI marker)")
    i = 2
    end = len(data) - 1
    while i < end:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xDA or marker == 0xD9:  # start of scan / end of image
            return
        if marker == 0xFF or 0xD0 <= marker <= 0xD8:  # padding / standalone
            i += 2
            continue
        if i + 4 > len(data):
            return
        seglen = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if seglen < 2:
            return
        yield marker, data[i + 4 : i + 2 + seglen]
        i += 2 + seglen


def _decode(buf: bytes, typ: int, count: int, endian: str) -> Any:
    """Decode one TIFF field value."""
    if typ == 2:  # ASCII
        return buf.split(b"\x00")[0].decode("utf-8", "replace")
    if typ in (3, 8):  # SHORT
        vals = struct.unpack(f"{endian}{count}H", buf[: 2 * count])
    elif typ in (4, 9):  # LONG
        vals = struct.unpack(f"{endian}{count}I", buf[: 4 * count])
    elif typ in (5, 10):  # RATIONAL
        vals = []
        for k in range(count):
            num, den = struct.unpack(f"{endian}II", buf[8 * k : 8 * k + 8])
            vals.append(num / den if den else 0.0)
    elif typ in (1, 6, 7):  # BYTE / UNDEFINED
        return buf[:count]
    else:
        return None
    return vals[0] if count == 1 else list(vals)


def _read_ifd(tiff: bytes, offset: int, endian: str, wanted: dict, out: dict,
              follow: bool = False) -> None:
    """Read one IFD, storing wanted tags into `out`; optionally follow sub-IFDs."""
    if offset <= 0 or offset + 2 > len(tiff):
        return
    count = struct.unpack(f"{endian}H", tiff[offset : offset + 2])[0]
    for n in range(count):
        e = offset + 2 + n * 12
        if e + 12 > len(tiff):
            return
        tag, typ, cnt = struct.unpack(f"{endian}HHI", tiff[e : e + 8])
        size = _TYPE_SIZE.get(typ, 0) * cnt
        if size == 0 or size > len(tiff):
            continue
        if size <= 4:
            raw = tiff[e + 8 : e + 8 + size]
        else:
            voff = struct.unpack(f"{endian}I", tiff[e + 8 : e + 12])[0]
            if voff + size > len(tiff):
                continue
            raw = tiff[voff : voff + size]
        try:
            value = _decode(raw, typ, cnt, endian)
        except (struct.error, UnicodeDecodeError):
            continue
        if follow and tag == _EXIF_IFD_POINTER and isinstance(value, int):
            _read_ifd(tiff, value, endian, _EXIF, out)
        elif follow and tag == _GPS_IFD_POINTER and isinstance(value, int):
            _read_ifd(tiff, value, endian, _GPS, out)
        elif tag in wanted:
            out[wanted[tag]] = value


def _dms_to_degrees(dms, ref: str | None) -> float | None:
    """Convert EXIF (deg, min, sec) + hemisphere ref to signed decimal degrees."""
    if not isinstance(dms, (list, tuple)) or len(dms) != 3:
        return None
    deg = dms[0] + dms[1] / 60 + dms[2] / 3600
    if ref and ref.upper() in ("S", "W"):
        deg = -deg
    return deg


def _parse_exif_datetime(text: str | None) -> datetime | None:
    if not text:
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


def read_frame(path: str) -> ArtemisFrame:
    """Parse one exported JPEG. Never raises on missing tags -- only on bad JPEGs."""
    with open(path, "rb") as fh:
        data = fh.read()

    tags: dict[str, Any] = {}
    for marker, payload in _segments(data):
        if marker != 0xE1 or not payload.startswith(b"Exif\x00\x00"):
            continue
        tiff = payload[6:]
        if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
            continue
        endian = "<" if tiff[:2] == b"II" else ">"
        ifd0 = struct.unpack(f"{endian}I", tiff[4:8])[0]
        _read_ifd(tiff, ifd0, endian, _IFD0, tags, follow=True)
        break

    bearing = tags.get("img_direction")
    return ArtemisFrame(
        path=path,
        lat=_dms_to_degrees(tags.get("lat"), tags.get("lat_ref")),
        lon=_dms_to_degrees(tags.get("lon"), tags.get("lon_ref")),
        bearing=float(bearing) % 360 if isinstance(bearing, (int, float)) else None,
        bearing_ref=(tags.get("img_direction_ref") or None),
        shot_at=_parse_exif_datetime(tags.get("datetime_original")),
        make=tags.get("make"),
        model=tags.get("model"),
        software=tags.get("software"),
        focal_length=tags.get("focal_length"),
    )
