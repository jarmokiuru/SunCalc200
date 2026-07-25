"""SunCalc200 — 200-degree rule checks from Artemis viewfinder frames."""

from .exif import ArtemisFrame, ExifError, read_frame
from .locations import Location, LocationRegister
from .rule import Verdict, check, format_spans, to_true_north, usable_spans

__all__ = [
    "ArtemisFrame", "ExifError", "read_frame",
    "Location", "LocationRegister",
    "Verdict", "check", "format_spans", "to_true_north", "usable_spans",
]
__version__ = "0.1.0"
