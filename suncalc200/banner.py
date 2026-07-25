"""
Read the data Artemis burns into the frame.

Artemis embeds nothing in EXIF -- verified against exports saved both with and
without the metadata setting enabled, which were byte-for-byte identical in
their (empty) EXIF. Everything the app knows is drawn into the image instead:

    top bar     Alexa Mini 2.8K 4:3 - 1.33:1 | 3 deg (U) 152 deg (SE) | Anamorphic/i 2x
    footer      Example Production / Sc. 1 / Shot 12 of 96
                Example Road 1, Somewhere, 00100
                Lat: 60,1699  Lon: 24,9384  ///example.words.here
                Taken on: 25. Jul 2026 at 11.50

So this is the primary source of position and bearing, not a fallback.

Requires Pillow and the tesseract binary. Both are optional at import time --
`available()` reports whether reading is possible, so the EXIF path still works
on a machine without them.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

try:  # pragma: no cover - trivial import guard
    from PIL import Image, ImageOps
    _HAVE_PIL = True
except ImportError:  # pragma: no cover
    _HAVE_PIL = False

# Cardinal labels Artemis prints beside the numeric bearing, as centre bearings.
# Artemis uses the 8-point rose -- it printed "SE" for 152 deg, which would be
# SSE on a 16-point one -- so an 8-point label tolerates a full +/-22.5 sector.
_CARDINALS = {
    "N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5,
    "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5,
    "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5,
    "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5,
}
_EIGHT_POINT = {"N", "NE", "E", "SE", "S", "SW", "W", "NW"}


def _cardinal_tolerance(cardinal: str) -> float:
    """Half-sector width, plus a degree of slack for rounding."""
    return 23.5 if cardinal in _EIGHT_POINT else 12.0

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    # Finnish abbreviations, in case the app follows system language
    "tammi": 1, "helmi": 2, "maalis": 3, "huhti": 4, "touko": 5, "kesa": 6,
    "heina": 7, "elo": 8, "syys": 9, "loka": 10, "marras": 11, "joulu": 12,
}

_RE_ORIENTATION = re.compile(
    r"(\d{1,2})\s*[°ᵒo]\s*\(\s*([UD])\s*\)\s*(\d{1,3})\s*[°ᵒo]\s*\(\s*([NSEW]{1,3})\s*\)",
    re.IGNORECASE,
)
_RE_LATLON = re.compile(
    r"Lat[:.]?\s*(-?\d{1,3}[.,]\d+)\s+Lon[:.]?\s*(-?\d{1,3}[.,]\d+)", re.IGNORECASE
)
_RE_TAKEN = re.compile(
    r"Taken\s+on[:.]?\s*(\d{1,2})\.?\s*([A-Za-zäöÄÖ]+)\.?\s*(\d{4})\s*at\s*(\d{1,2})[.:](\d{2})",
    re.IGNORECASE,
)
_RE_SHOT = re.compile(r"Shot\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)
_RE_SCENE = re.compile(r"\bS[ceo]\.?\s*([0-9A-Za-z]+)")  # OCR reads "Sc." as "Se."/"So."
_RE_W3W = re.compile(r"(///[a-zä-ö]+\.[a-zä-ö]+\.[a-zä-ö]+)", re.IGNORECASE)
_RE_FOCAL = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*mm", re.IGNORECASE)


class BannerError(Exception):
    """Raised when the banner cannot be read at all."""


@dataclass
class Banner:
    """What we recovered from the burned-in overlay."""

    path: str
    lat: float | None = None
    lon: float | None = None
    bearing: float | None = None
    cardinal: str | None = None
    tilt: float | None = None
    tilt_dir: str | None = None
    shot_at: datetime | None = None
    project: str | None = None
    scene: str | None = None
    shot: str | None = None
    address: str | None = None
    what3words: str | None = None
    focal_length: float | None = None
    raw_text: str = ""
    warnings: tuple[str, ...] = ()

    @property
    def has_position(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def has_bearing(self) -> bool:
        return self.bearing is not None

    def label(self) -> str | None:
        """A scene/shot label for output, when the frame carries one."""
        bits = []
        if self.scene:
            bits.append(f"Sc. {self.scene}")
        if self.shot:
            bits.append(f"shot {self.shot}")
        return " / ".join(bits) if bits else None


def available() -> tuple[bool, str]:
    """Whether banner reading can run here, and why not if it cannot."""
    if not _HAVE_PIL:
        return False, "Pillow is not installed (pip install Pillow)"
    if shutil.which("tesseract") is None:
        return False, "tesseract is not installed (apt-get install tesseract-ocr)"
    return True, ""


def _ocr(image, invert: bool, scale: int = 3) -> str:
    """OCR one crop, upscaled; Artemis text is clean so no thresholding needed."""
    grey = image.convert("L").resize(
        (image.width * scale, image.height * scale), Image.LANCZOS
    )
    if invert:
        grey = ImageOps.invert(grey)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        grey.save(tmp_path)
        proc = subprocess.run(
            ["tesseract", tmp_path, "stdout", "--psm", "6"],
            capture_output=True, text=True, timeout=60,
        )
        return proc.stdout
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def _row_is_dark(image, y: int, threshold: int = 90) -> bool:
    row = image.crop((0, y, image.width, y + 1)).convert("L")
    px = list(row.getdata())
    return sum(px) / len(px) < threshold


def _row_is_light(image, y: int, threshold: int = 200) -> bool:
    row = image.crop((0, y, image.width, y + 1)).convert("L")
    px = list(row.getdata())
    return sum(px) / len(px) > threshold


def _find_regions(image):
    """
    Locate the dark top bar and the light footer by row luminance.

    Measured rather than hardcoded, so this survives a different device
    aspect ratio or a future layout tweak. The footer is split into its left
    text column and the whole strip: the footer carries three columns (text
    block, FOV/focal, notes box) and OCR-ing it as one region interleaves them.
    """
    h, w = image.height, image.width
    top = 0
    while top < h // 8 and _row_is_dark(image, top):
        top += 1

    y = h - 1
    while y > h // 2 and _row_is_light(image, y):
        y -= 1
    footer_top = min(y + 1, h - 1)

    top_box = (0, 0, w, max(top, 1))
    footer_box = (0, footer_top, w, h)
    left_col_box = (0, footer_top, int(w * 0.40), h)
    return top_box, footer_box, left_col_box


def _is_field_line(line: str) -> bool:
    """True for footer lines that are a known field rather than the project name."""
    lowered = line.lower()
    return (
        "lat" in lowered
        or "taken on" in lowered
        or lowered.startswith("///")
        or lowered.startswith("notes")
        or bool(_RE_SHOT.search(line))
        or bool(_RE_SCENE.match(line))
    )


def _parse_datetime(text: str) -> datetime | None:
    m = _RE_TAKEN.search(text)
    if not m:
        return None
    day, month_word, year, hh, mm = m.groups()
    key = month_word.strip().lower()[:5]
    month = _MONTHS.get(key) or _MONTHS.get(key[:3])
    if not month:
        return None
    try:
        return datetime(int(year), month, int(day), int(hh), int(mm))
    except ValueError:
        return None


def read_banner(path: str) -> Banner:
    """Parse the burned-in overlay of one Artemis export."""
    ok, why = available()
    if not ok:
        raise BannerError(why)

    image = Image.open(path)
    top_box, footer_box, left_col_box = _find_regions(image)
    return parse_banner(
        path,
        top_text=_ocr(image.crop(top_box), invert=True),
        footer_text=_ocr(image.crop(footer_box), invert=False),
        left_text=_ocr(image.crop(left_col_box), invert=False),
    )


def parse_banner(path: str, top_text: str, footer_text: str, left_text: str) -> Banner:
    """
    Turn OCR output into a Banner. Pure -- no image handling, no tesseract.

    Split out from read_banner so the parsing can be tested against captured
    OCR strings, quirks and all ("Se." for "Sc.", a dropped umlaut in a place name),
    on machines with no OCR stack installed.
    """
    text = f"{top_text}\n{footer_text}"
    warnings: list[str] = []
    bearing = cardinal = tilt = tilt_dir = None
    m = _RE_ORIENTATION.search(top_text) or _RE_ORIENTATION.search(text)
    if m:
        tilt = float(m.group(1))
        tilt_dir = m.group(2).upper()
        bearing = float(m.group(3)) % 360
        cardinal = m.group(4).upper()
        expected = _CARDINALS.get(cardinal)
        if expected is not None:
            delta = abs((bearing - expected + 180) % 360 - 180)
            if delta > _cardinal_tolerance(cardinal):
                warnings.append(
                    f"bearing {bearing:.0f}° disagrees with printed cardinal "
                    f"{cardinal} — suspected OCR misread"
                )

    lat = lon = None
    m = _RE_LATLON.search(text)
    if m:
        lat = float(m.group(1).replace(",", "."))
        lon = float(m.group(2).replace(",", "."))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            warnings.append(f"implausible coordinates {lat}, {lon} — ignoring")
            lat = lon = None

    focal = None
    m = _RE_FOCAL.search(footer_text)
    if m and len(m.group(1).split(".")[0]) >= 2:  # "32mm", not a stray digit
        focal = float(m.group(1))

    # Project / scene / shot / address live in the footer's left column only.
    scene = shot = project = address = w3w = None
    m = _RE_SHOT.search(left_text)
    if m:
        shot = f"{m.group(1)} of {m.group(2)}"
    m = _RE_SCENE.search(left_text)
    if m and any(ch.isdigit() for ch in m.group(1)):
        scene = m.group(1)
    m = _RE_W3W.search(left_text)
    if m:
        w3w = m.group(1)

    lines = [ln.strip() for ln in left_text.splitlines() if ln.strip()]
    for ln in lines:
        if _is_field_line(ln):
            continue
        if sum(ch.isalpha() for ch in ln) >= 3:
            project = ln
            break
    for ln in lines:
        if ln == project or "Lat" in ln or _RE_SHOT.search(ln):
            continue
        # An address line carries a postcode and a comma-separated locality.
        if re.search(r"\b\d{4,5}\b", ln) and "," in ln:
            address = ln
            break

    if bearing is None and lat is None:
        warnings.append("no bearing or coordinates found in the banner")

    return Banner(
        path=path, lat=lat, lon=lon, bearing=bearing, cardinal=cardinal,
        tilt=tilt, tilt_dir=tilt_dir, shot_at=_parse_datetime(text),
        project=project, scene=scene, shot=shot, address=address,
        what3words=w3w, focal_length=focal, raw_text=text,
        warnings=tuple(warnings),
    )
