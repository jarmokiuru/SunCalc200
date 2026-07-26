"""
200-degree rule evaluation on top of the NOAA solar model.

Adds the four things a raw sun-position call does not handle, decided with
Jarmo on 2026-07-25:

  0. Window and polarity. The "200 degrees" is the scene's visible area, NOT
     the sun window. For a given shooting time the sun must sit within +/-45
     of the PSA -- a 90 degree band -- which keeps one side about three
     quarters back-lit and the other a quarter front-lit, reversing over the
     following two to four hours. Inside that band PASSES; beyond it the
     offset is too great and it FAILS. Driving scenes keep the opposite
     sense: their narrow +/-20 is an exclusion zone.
  1. True north. Solar azimuth is true-north referenced. A magnetic EXIF
     heading must have declination applied before it can be compared.
  2. Shoot date, not scout date. The date always comes from the caller.
  3. Bearing provenance. Every result carries where its PSA came from, so a
     compass reading skewed by a steel barn is visible rather than silent.
  4. Sun-below-horizon guard. The geometry still computes at 01:30; the rule
     is meaningless there, so it reports SUN DOWN instead of a verdict.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .solar import angular_distance, evaluate_window, solar_position

# Window half-widths. WINDOW_EXT is the sun-acceptance band around the PSA,
# +/-45 for a 90 degree total -- not the 200 degrees of scene coverage that
# gives the rule its name.
WINDOW_EXT = 45.0
WINDOW_ROAD = 20.0
WINDOW_BLACKOUT = 90.0

# Below this solar altitude the rule stops meaning anything.
DEFAULT_MIN_ALTITUDE = 0.0


@dataclass
class Verdict:
    """One scene, one clock time, one answer."""

    label: str
    status: str  # PASS | FAIL | SUN DOWN
    action: str  # OK | SHIFT | REPLAN | SUN DOWN
    altitude: float
    azimuth: float
    psa: float
    distance: float
    window: float
    shift_to: datetime | None = None
    psa_source: str = "unknown"
    notes: tuple[str, ...] = ()

    def compact(self) -> str:
        """The one-liner that goes into a call sheet reply."""
        if self.action == "SUN DOWN":
            return f"{self.label} — SUN DOWN (alt {self.altitude:.1f}°, rule N/A)"
        if self.action == "OK":
            return f"{self.label} — OK"
        if self.action == "SHIFT":
            return f"{self.label} — SHIFT to {self.shift_to.strftime('%H:%M')}"
        return f"{self.label} — REPLAN (no in-day shift clears it)"


def to_true_north(bearing: float, ref: str | None, declination: float | None) -> tuple[float, str]:
    """
    Convert a compass bearing to true north.

    ref is the EXIF GPSImgDirectionRef: "T" (already true) or "M" (magnetic).
    declination is degrees east-positive for the location; for Finland it runs
    roughly +8 to +11. Returns (true_bearing, provenance_note).

    A magnetic bearing with no declination supplied is returned unchanged and
    flagged -- we do not guess a declination, because a wrong one is worse than
    a known-missing one.
    """
    if ref and ref.upper().startswith("T"):
        return bearing % 360, "true north (per EXIF)"
    if ref and ref.upper().startswith("M"):
        if declination is None:
            return bearing % 360, "MAGNETIC, uncorrected — supply declination"
        return (bearing + declination) % 360, f"magnetic {bearing:.0f}° + {declination:+.1f}° declination"
    if declination:
        return (bearing + declination) % 360, f"assumed magnetic + {declination:+.1f}° declination"
    return bearing % 360, "reference unknown, taken as true"


def check(
    lat: float,
    lon: float,
    tz: float,
    when: datetime,
    psa: float,
    *,
    label: str = "",
    window: float = WINDOW_EXT,
    day_start: str = "05:00",
    day_end: str = "23:00",
    min_altitude: float = DEFAULT_MIN_ALTITUDE,
    psa_source: str = "unknown",
    notes: tuple[str, ...] = (),
    inside_is_pass: bool = True,
) -> Verdict:
    """Evaluate one scene at one clock time against the 200-degree rule."""
    altitude, azimuth = solar_position(
        lat, lon, tz, when.year, when.month, when.day, when.hour, when.minute
    )
    distance = angular_distance(azimuth, psa)
    label = label or when.strftime("%Y-%m-%d %H:%M")

    if altitude < min_altitude:
        return Verdict(
            label=label, status="SUN DOWN", action="SUN DOWN", altitude=altitude,
            azimuth=azimuth, psa=psa, distance=distance, window=window,
            psa_source=psa_source, notes=notes,
        )

    status, _ = evaluate_window(azimuth, psa, window, inside_is_pass)
    if status == "PASS":
        return Verdict(
            label=label, status=status, action="OK", altitude=altitude,
            azimuth=azimuth, psa=psa, distance=distance, window=window,
            psa_source=psa_source, notes=notes,
        )

    shift_to = _nearest_usable(
        lat, lon, tz, when, psa, window, day_start, day_end, min_altitude,
        inside_is_pass
    )
    return Verdict(
        label=label, status=status, action="SHIFT" if shift_to else "REPLAN",
        altitude=altitude, azimuth=azimuth, psa=psa, distance=distance,
        window=window, shift_to=shift_to, psa_source=psa_source, notes=notes,
    )


def _nearest_usable(lat, lon, tz, ref, psa, window, day_start, day_end, min_altitude,
                    inside_is_pass=True):
    """Nearest time inside the shoot day where the rule passes AND the sun is up."""
    spans = usable_spans(
        lat, lon, tz, ref.date(), psa,
        window=window, day_start=day_start, day_end=day_end,
        min_altitude=min_altitude, inside_is_pass=inside_is_pass,
    )
    if not spans:
        return None
    candidates = []
    for start, end in spans:
        candidates.extend([start, end])
    return min(candidates, key=lambda dt: abs((dt - ref).total_seconds()))


def usable_spans(
    lat: float,
    lon: float,
    tz: float,
    day,
    psa: float,
    *,
    window: float = WINDOW_EXT,
    day_start: str = "05:00",
    day_end: str = "23:00",
    min_altitude: float = DEFAULT_MIN_ALTITUDE,
    step_minutes: int = 1,
    inside_is_pass: bool = True,
) -> list[tuple[datetime, datetime]]:
    """
    Every contiguous window on `day` where the sun is up and the rule passes.

    This is the answer you actually want before the schedule is locked: not a
    verdict on one clock time, but the spans the setup is shootable at all.
    """
    sh, sm = (int(x) for x in day_start.split(":"))
    eh, em = (int(x) for x in day_end.split(":"))
    cursor = datetime(day.year, day.month, day.day, sh, sm)
    stop = datetime(day.year, day.month, day.day, eh, em)

    spans: list[tuple[datetime, datetime]] = []
    open_at: datetime | None = None
    last_ok: datetime | None = None

    while cursor <= stop:
        altitude, azimuth = solar_position(
            lat, lon, tz, cursor.year, cursor.month, cursor.day, cursor.hour, cursor.minute
        )
        status, _ = evaluate_window(azimuth, psa, window, inside_is_pass)
        ok = altitude >= min_altitude and status == "PASS"
        if ok and open_at is None:
            open_at = cursor
        elif not ok and open_at is not None:
            spans.append((open_at, last_ok))
            open_at = None
        if ok:
            last_ok = cursor
        cursor += timedelta(minutes=step_minutes)

    if open_at is not None and last_ok is not None:
        spans.append((open_at, last_ok))
    return spans


def format_spans(spans: list[tuple[datetime, datetime]]) -> str:
    if not spans:
        return "no usable window"
    return ", ".join(f"{s.strftime('%H:%M')}–{e.strftime('%H:%M')}" for s, e in spans)
