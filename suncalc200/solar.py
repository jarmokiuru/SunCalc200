#!/usr/bin/env python3
"""
solar_position.py — NOAA low-precision solar position model + PSA / 200-degree
rule evaluation, bundled with the psa-200-rule-check skill.

No third-party dependencies (stdlib only) — this runs in sandboxes without
network/pip access.

Core algorithm: NOAA Solar Calculator formulas (Meeus low-precision solar
position), the same model documented in the shot-planning sun-geometry
reference. Accurate to within ~0.01 degrees for azimuth/altitude, which is
far tighter than any PSA bearing will ever be specified.

--------------------------------------------------------------------------
LIBRARY USE
--------------------------------------------------------------------------
    from solar_position import solar_position
    alt, az = solar_position(lat=60.1699, lon=24.9384, tz=3,
                              year=2026, month=7, day=14, hour=14, minute=15)

--------------------------------------------------------------------------
CLI USE
--------------------------------------------------------------------------
Single check:
    python3 solar_position.py --lat 60.1699 --lon 24.9384 --tz 3 \
        --date 2026-07-14 --time 14:15 --psa 45

Driving/road scene (threshold defaults to 20 instead of 45):
    python3 solar_position.py --lat ... --lon ... --tz 3 --date ... --time ... \
        --psa 270 --mode road

Blackout window (INT, facing bearing instead of PSA; reports hard cutoff):
    python3 solar_position.py --lat ... --lon ... --tz 3 --date ... --time ... \
        --psa 180 --mode blackout

Sun-only (no PSA supplied — just report position):
    python3 solar_position.py --lat ... --lon ... --tz 3 --date ... --time ...

Compact one-line output (for dropping into a call sheet comment):
    ... --format compact
"""

import argparse
import math
import sys
from datetime import datetime, timedelta


# --------------------------------------------------------------------------
# Core NOAA solar position model
# --------------------------------------------------------------------------

def _julian_day(year, month, day, hour, minute, second):
    """Julian Day for a UTC calendar date/time."""
    if month <= 2:
        year -= 1
        month += 12
    a = math.floor(year / 100)
    b = 2 - a + math.floor(a / 4)
    day_frac = day + (hour + minute / 60 + second / 3600) / 24
    jd = (math.floor(365.25 * (year + 4716)) + math.floor(30.6001 * (month + 1))
          + day_frac + b - 1524.5)
    return jd


def solar_position(lat, lon, tz, year, month, day, hour, minute, second=0):
    """
    Returns (altitude_deg, azimuth_deg) for the given LOCAL date/time.
    lat: degrees N (negative for S)
    lon: degrees E (negative for W)
    tz:  local UTC offset in hours (e.g. 3 for EEST)
    Azimuth measured clockwise from true north. Altitude: 0 = horizon,
    90 = overhead, negative = below horizon.
    """
    # Convert local time -> UTC for Julian Day
    local_dt = datetime(year, month, day, hour, minute, int(second))
    utc_dt = local_dt - timedelta(hours=tz)

    jd = _julian_day(utc_dt.year, utc_dt.month, utc_dt.day,
                      utc_dt.hour, utc_dt.minute, utc_dt.second)
    t = (jd - 2451545.0) / 36525.0

    # Geometric mean longitude of the sun (deg)
    l0 = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360

    # Geometric mean anomaly of the sun (deg)
    m = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    m_rad = math.radians(m)

    # Eccentricity of earth's orbit
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)

    # Equation of center
    c = (math.sin(m_rad) * (1.914602 - t * (0.004817 + 0.000014 * t))
         + math.sin(2 * m_rad) * (0.019993 - 0.000101 * t)
         + math.sin(3 * m_rad) * 0.000289)

    true_long = l0 + c
    true_anom = m + c  # noqa: F841 (kept for clarity / potential radius-vector use)

    # Apparent longitude (corrected for nutation/aberration, approx)
    omega = 125.04 - 1934.136 * t
    lambda_app = true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))
    lambda_rad = math.radians(lambda_app)

    # Mean obliquity of the ecliptic
    seconds = 21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))
    eps0 = 23 + (26 + seconds / 60) / 60

    # Corrected obliquity
    eps = eps0 + 0.00256 * math.cos(math.radians(omega))
    eps_rad = math.radians(eps)

    # Solar declination
    decl_rad = math.asin(math.sin(eps_rad) * math.sin(lambda_rad))
    decl = math.degrees(decl_rad)

    # Equation of time (minutes)
    y = math.tan(eps_rad / 2) ** 2
    l0_rad = math.radians(l0)
    eqtime = 4 * math.degrees(
        y * math.sin(2 * l0_rad)
        - 2 * e * math.sin(m_rad)
        + 4 * e * y * math.sin(m_rad) * math.cos(2 * l0_rad)
        - 0.5 * y * y * math.sin(4 * l0_rad)
        - 1.25 * e * e * math.sin(2 * m_rad)
    )

    # True solar time (minutes)
    time_offset = eqtime + 4 * lon - 60 * tz
    tst = (hour * 60 + minute + second / 60) + time_offset

    # Hour angle (deg)
    ha = tst / 4 - 180
    if ha < -180:
        ha += 360

    lat_rad = math.radians(lat)
    ha_rad = math.radians(ha)

    # Solar zenith angle
    cos_zenith = (math.sin(lat_rad) * math.sin(decl_rad)
                  + math.cos(lat_rad) * math.cos(decl_rad) * math.cos(ha_rad))
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith = math.degrees(math.acos(cos_zenith))
    altitude = 90 - zenith

    # Solar azimuth angle (clockwise from north)
    zenith_rad = math.radians(zenith)
    if abs(math.sin(zenith_rad)) < 1e-6:
        azimuth = 180.0  # sun at zenith/nadir singularity — bearing undefined
    else:
        cos_az = ((math.sin(lat_rad) * math.cos(zenith_rad) - math.sin(decl_rad))
                  / (math.cos(lat_rad) * math.sin(zenith_rad)))
        cos_az = max(-1.0, min(1.0, cos_az))
        az_acos = math.degrees(math.acos(cos_az))
        if ha > 0:
            azimuth = (az_acos + 180) % 360
        else:
            azimuth = (540 - az_acos) % 360

    return altitude, azimuth


# --------------------------------------------------------------------------
# PSA / 200-degree rule evaluation
# --------------------------------------------------------------------------

def angular_distance(a, b):
    """Smallest absolute difference between two compass bearings (0-180)."""
    d = abs(a - b) % 360
    return min(d, 360 - d)


def evaluate_window(azimuth, psa, window, inside_is_pass=True):
    """
    window = half-width in degrees.

    inside_is_pass=True -- the sun-acceptance band. PSA is the direction the
    camera looks, and for a given shooting time the sun must sit within
    psa +/- 45 (a 90 degree band): in front of the camera and behind the
    subject, back- or side-lit. PASS. Beyond it the offset is too great and
    the subject goes front-lit. FAIL. Note the 200 degrees the rule is named
    for is the scene's visible area, not this window.

    inside_is_pass=False -- driving scenes, where the narrow +/-20 window is an
    exclusion zone: the sun that close to the direction of travel is straight
    down the lens.

    Returns (status, angular_distance_from_psa).
    """
    dist = angular_distance(azimuth, psa)
    inside = dist <= window
    status = "PASS" if inside == inside_is_pass else "FAIL"
    return status, dist


def classify_action(status, before, after, ref_dt, day_start="05:00", day_end="23:00"):
    """
    Collapses status + nearest crossings into a single call-sheet-ready verdict:
      ("OK", None)                  — PASS, nothing to do
      ("SHIFT", datetime)           — FAIL, but a same-day shift inside the
                                        practical shoot-day window fixes it
      ("REPLAN", None)              — FAIL, and no in-window shift fixes it —
                                        this is a coverage/blocking conversation,
                                        not a call-time tweak
    day_start/day_end bound what counts as a usable shift (HH:MM strings).
    """
    if status == "PASS":
        return "OK", None

    ds_h, ds_m = (int(x) for x in day_start.split(":"))
    de_h, de_m = (int(x) for x in day_end.split(":"))
    day_lo = ref_dt.replace(hour=ds_h, minute=ds_m, second=0, microsecond=0)
    day_hi = ref_dt.replace(hour=de_h, minute=de_m, second=0, microsecond=0)

    candidates = []
    for c in (before, after):
        if c is None:
            continue
        dt = c[0]
        if dt.date() == ref_dt.date() and day_lo <= dt <= day_hi:
            candidates.append(dt)

    if not candidates:
        return "REPLAN", None

    nearest = min(candidates, key=lambda dt: abs((dt - ref_dt).total_seconds()))
    return "SHIFT", nearest


def scan_for_crossings(lat, lon, tz, year, month, day, hour, minute, psa, window,
                        span_hours=10, step_minutes=1, inside_is_pass=True):
    """
    Scans +/- span_hours around the given local time in step_minutes
    increments. Returns the nearest crossing time BEFORE and AFTER the
    reference time where status flips (FAIL<->PASS), as (before, after)
    tuples of (datetime, status_after_crossing) or None if not found in range.
    """
    ref = datetime(year, month, day, hour, minute)
    ref_alt, ref_az = solar_position(lat, lon, tz, year, month, day, hour, minute)
    ref_status, _ = evaluate_window(ref_az, psa, window, inside_is_pass)

    def status_at(dt):
        alt, az = solar_position(lat, lon, tz, dt.year, dt.month, dt.day,
                                  dt.hour, dt.minute, dt.second)
        return evaluate_window(az, psa, window, inside_is_pass)[0]

    before = None
    t = ref
    for _ in range(int(span_hours * 60 / step_minutes)):
        t = t - timedelta(minutes=step_minutes)
        s = status_at(t)
        if s != ref_status:
            # Return the crossing minute itself, in its own status -- the same
            # convention the forward scan uses. Returning t + one step gave the
            # first minute of the OLD status instead, so a FAIL at 16:00 was
            # answered with "shift to 14:16" when 14:16 also fails and 14:15
            # is the last minute that passes.
            before = (t, s)
            break

    after = None
    t = ref
    for _ in range(int(span_hours * 60 / step_minutes)):
        t = t + timedelta(minutes=step_minutes)
        s = status_at(t)
        if s != ref_status:
            after = (t, s)
            break

    return before, after


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description="PSA / 200-degree rule sun check")
    p.add_argument("--lat", type=float, required=True)
    p.add_argument("--lon", type=float, required=True)
    p.add_argument("--tz", type=float, required=True, help="local UTC offset, e.g. 3 for EEST")
    p.add_argument("--date", required=True, help="YYYY-MM-DD")
    p.add_argument("--time", required=True, help="HH:MM (scheduled clock time)")
    p.add_argument("--psa", type=float, default=None,
                   help="PSA bearing in degrees (or facing bearing for blackout mode)")
    p.add_argument("--mode", choices=["ext", "inverse", "blackout", "road"], default="ext")
    p.add_argument("--window", type=float, default=None,
                   help="override half-width in degrees (default 45, or 20 for road)")
    p.add_argument("--scan", action="store_true", help="scan for nearest pass/fail crossings")
    p.add_argument("--format", choices=["full", "compact"], default="full")
    p.add_argument("--label", default=None, help="scene/location label for output")
    p.add_argument("--day-start", default="05:00", help="practical shoot-day start, for SHIFT-vs-REPLAN classification")
    p.add_argument("--day-end", default="23:00", help="practical shoot-day end, for SHIFT-vs-REPLAN classification")
    args = p.parse_args()

    year, month, day = (int(x) for x in args.date.split("-"))
    hour, minute = (int(x) for x in args.time.split(":"))

    altitude, azimuth = solar_position(args.lat, args.lon, args.tz,
                                        year, month, day, hour, minute)

    window = args.window
    if window is None:
        window = 20 if args.mode == "road" else 45

    label = args.label or f"{args.date} {args.time}"

    if args.psa is None:
        # Sun-position-only report, no pass/fail
        if args.format == "compact":
            print(f"{label} — sun alt {altitude:.1f}° / az {azimuth:.1f}°")
        else:
            print(f"Label: {label}")
            print(f"Sun altitude: {altitude:.2f}°")
            print(f"Sun azimuth: {azimuth:.2f}° (from N, clockwise)")
        return

    if args.mode == "inverse":
        # Shooting toward the light source intentionally — report window state,
        # not pass/fail. "Inside" the +/-window means sun IS toward camera (on-axis).
        dist = angular_distance(azimuth, args.psa)
        on_axis = dist <= window
        state = "ON-AXIS (toward light, as intended)" if on_axis else "OFF-AXIS (sun has moved away from PSA)"
        if args.format == "compact":
            short_state = "ON-AXIS" if on_axis else "OFF-AXIS"
            print(f"{label} — {short_state}")
        else:
            print(f"Label: {label}")
            print(f"Mode: INT — Inverse 200°")
            print(f"Sun altitude / azimuth: {altitude:.2f}° / {azimuth:.2f}°")
            print(f"PSA: {args.psa}° · Angular distance: {dist:.2f}°")
            print(f"State: {state}")
        return

    if args.mode == "blackout":
        # Facing bearing = args.psa. Direct light available while sun is within
        # +/- window (default 90, i.e. front hemisphere) of the facing bearing.
        window = args.window if args.window is not None else 90
        dist = angular_distance(azimuth, args.psa)
        lit = dist <= window
        status_word = "LIT (direct light still reaches window)" if lit else "BLACKOUT (indirect/controlled light only)"
        before, after = scan_for_crossings(args.lat, args.lon, args.tz, year, month, day,
                                            hour, minute, args.psa, window)
        if args.format == "compact":
            if lit and after:
                print(f"{label} — LIT until {after[0].strftime('%H:%M')}")
            elif lit:
                print(f"{label} — LIT")
            else:
                print(f"{label} — BLACKOUT")
        else:
            print(f"Label: {label}")
            print(f"Mode: INT — Blackout window (facing {args.psa}°, window ±{window}°)")
            print(f"Sun altitude / azimuth: {altitude:.2f}° / {azimuth:.2f}°")
            print(f"Status: {status_word}")
            if lit and after:
                print(f"Hard end-time (blackout begins): {after[0].strftime('%Y-%m-%d %H:%M')}")
            elif not lit and before:
                # before[0] is the last minute with direct light, not the first
                # dark one -- phrase it that way rather than shifting the value.
                print(f"Last direct light at: {before[0].strftime('%Y-%m-%d %H:%M')}")
        return

    # ext / road modes: standard pass/fail
    inside_is_pass = args.mode != "road"
    status, dist = evaluate_window(azimuth, args.psa, window, inside_is_pass)
    ref_dt = datetime(year, month, day, hour, minute)

    # Compact always resolves to a decision (OK / SHIFT <time> / REPLAN), even
    # without --scan — that's the point of the short format. --scan additionally
    # unlocks the exact boundary times in the full-format output.
    before = after = None
    if status == "FAIL":
        before, after = scan_for_crossings(args.lat, args.lon, args.tz, year, month, day,
                                            hour, minute, args.psa, window, inside_is_pass=inside_is_pass)

    if args.format == "compact":
        if status == "PASS":
            print(f"{label} — OK")
        else:
            action, when = classify_action(status, before, after, ref_dt,
                                            args.day_start, args.day_end)
            if action == "SHIFT":
                print(f"{label} — SHIFT to {when.strftime('%H:%M')}")
            else:
                print(f"{label} — REPLAN (no in-day shift clears it)")
    else:
        shift_note = ""
        if status == "FAIL":
            parts = []
            if before:
                parts.append(f"≤{before[0].strftime('%H:%M')}")
            if after:
                parts.append(f"≥{after[0].strftime('%H:%M')}")
            if parts:
                shift_note = " or ".join(parts)
        print(f"Label: {label}")
        print(f"Mode: {'Driving (±' + str(window) + '°)' if args.mode == 'road' else 'EXT — Follow 200°'}")
        print(f"Sun altitude / azimuth: {altitude:.2f}° / {azimuth:.2f}°")
        print(f"PSA: {args.psa}° · Window: ±{window}° · Angular distance: {dist:.2f}°")
        print(f"Result: {status}" + (" (front-lit, sun behind camera)" if status == "FAIL" else " (back/side-lit)"))
        if shift_note:
            print(f"Nearest time-shift for PASS: {shift_note}")
        action, when = classify_action(status, before, after, ref_dt, args.day_start, args.day_end) if status == "FAIL" else ("OK", None)
        if status == "FAIL":
            print(f"Verdict: {action}" + (f" to {when.strftime('%H:%M')}" if action == "SHIFT" else " — no in-day shift clears it, replan coverage"))


if __name__ == "__main__":
    main()
