"""
Location register.

Two jobs:

  1. Supply what a stripped frame no longer has. GPS is never burned into the
     Artemis banner, so when EXIF is gone it can only come from here.
  2. Override a compass reading you do not trust. The EXIF heading is a
     default, not gospel -- nearby metal skews the phone compass, and at the
     edge of a +/-100 window that flips a verdict.

Format is plain JSON so it can live in the production folder and be edited by
someone who is not going to open a Python file:

    {
      "Location A": {
        "lat": 60.1699, "lon": 24.9384, "tz": 3,
        "declination": 10.5,
        "psa": 305,
        "note": "PSA measured with handheld compass, not phone"
      }
    }

Matching is case-insensitive on the key, and a frame is matched to a location
by an explicit --location flag or by the nearest registered GPS position.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt
from pathlib import Path


@dataclass
class Location:
    name: str
    lat: float | None = None
    lon: float | None = None
    tz: float | None = None
    declination: float | None = None
    psa: float | None = None
    day_start: str | None = None
    day_end: str | None = None
    note: str | None = None


class LocationRegister:
    def __init__(self, locations: dict[str, Location] | None = None):
        self._by_name = {k.lower(): v for k, v in (locations or {}).items()}

    @classmethod
    def load(cls, path: str | Path) -> "LocationRegister":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        out: dict[str, Location] = {}
        for name, body in raw.items():
            if not isinstance(body, dict):
                raise ValueError(f"location {name!r} must be an object")
            unknown = set(body) - {
                "lat", "lon", "tz", "declination", "psa",
                "day_start", "day_end", "note",
            }
            if unknown:
                raise ValueError(f"location {name!r}: unknown key(s) {sorted(unknown)}")
            out[name] = Location(name=name, **body)
        return cls(out)

    def get(self, name: str | None) -> Location | None:
        if not name:
            return None
        return self._by_name.get(name.lower())

    def nearest(self, lat: float, lon: float, max_km: float = 2.0) -> Location | None:
        """Match a frame to a registered location by proximity."""
        best, best_km = None, None
        for loc in self._by_name.values():
            if loc.lat is None or loc.lon is None:
                continue
            km = _haversine_km(lat, lon, loc.lat, loc.lon)
            if best_km is None or km < best_km:
                best, best_km = loc, km
        if best is not None and best_km is not None and best_km <= max_km:
            return best
        return None

    def __len__(self) -> int:
        return len(self._by_name)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = (sin(dlat / 2) ** 2
         + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2)
    return 2 * r * asin(sqrt(a))
