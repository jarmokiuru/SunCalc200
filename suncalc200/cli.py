"""
suncalc200 — 200-degree rule check over a folder of Artemis viewfinder frames.

    suncalc200 scout/ --date 2026-08-12 --tz 3 --locations locations.json
    suncalc200 scout/IMG_0001.jpeg --date 2026-08-12 --tz 3 --psa 305 \
        --lat 60.1699 --lon 24.9384 --spans

Output is the compact verdict line from the psa-200-rule-check skill, one per
frame: `OK`, `SHIFT to HH:MM`, or `REPLAN`.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from .banner import Banner, BannerError, read_banner
from .banner import available as banner_available
from .exif import ExifError, ArtemisFrame, read_frame
from .locations import Location, LocationRegister
from .rule import (
    WINDOW_EXT,
    WINDOW_ROAD,
    check,
    format_spans,
    to_true_north,
    usable_spans,
)

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".JPG", ".JPEG"}


def collect_frames(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            found.extend(sorted(q for q in p.rglob("*") if q.suffix in IMAGE_SUFFIXES))
        elif p.exists():
            found.append(p)
        else:
            print(f"warning: {raw} does not exist", file=sys.stderr)
    return found


def resolve(frame: ArtemisFrame, banner: Banner | None, loc: Location | None,
            args) -> tuple[dict, list[str]]:
    """
    Merge the banner, EXIF, the location register and CLI flags into one input set.

    Precedence, most explicit first:
        CLI flag > location register > burned-in banner > EXIF.

    The banner outranks EXIF because Artemis writes everything into pixels and
    nothing into EXIF -- see banner.py. Returns (fields, problems); problems is
    empty when the frame is checkable.
    """
    problems: list[str] = []
    notes: list[str] = []

    lat = args.lat if args.lat is not None else (loc.lat if loc else None)
    lon = args.lon if args.lon is not None else (loc.lon if loc else None)
    if lat is None or lon is None:
        if banner is not None and banner.has_position:
            lat, lon = banner.lat, banner.lon
            notes.append("GPS from banner")
        elif frame.has_position:
            lat, lon = frame.lat, frame.lon
            notes.append("GPS from EXIF")
        else:
            problems.append("no GPS (not in banner or EXIF, no --lat/--lon, no location match)")

    tz = args.tz if args.tz is not None else (loc.tz if loc else None)
    if tz is None:
        problems.append("no timezone (--tz, or 'tz' in the location register)")

    declination = args.declination
    if declination is None and loc is not None:
        declination = loc.declination

    psa_source = "unknown"
    if args.psa is not None:
        psa, psa_source = args.psa % 360, "--psa flag"
    elif loc is not None and loc.psa is not None:
        psa, psa_source = loc.psa % 360, f"location register ({loc.name})"
    elif banner is not None and banner.has_bearing:
        # The banner prints no M/T reference, so treat it as magnetic unless
        # told otherwise -- that is what a phone compass reports.
        psa, note = to_true_north(banner.bearing, "M", declination)
        psa_source = f"banner heading — {note}"
        if declination is None:
            problems.append(
                "banner heading has no declination applied "
                "(--declination, or 'declination' in the location register)"
            )
    elif frame.has_bearing:
        psa, note = to_true_north(frame.bearing, frame.bearing_ref, declination)
        psa_source = f"EXIF heading — {note}"
        if frame.bearing_ref and frame.bearing_ref.upper().startswith("M") and declination is None:
            problems.append(
                "magnetic EXIF heading with no declination "
                "(--declination, or 'declination' in the location register)"
            )
    else:
        psa = None
        problems.append("no PSA (not in banner or EXIF, no --psa, none in the location register)")

    fields = {
        "lat": lat, "lon": lon, "tz": tz, "psa": psa,
        "psa_source": psa_source, "notes": tuple(notes),
        "day_start": args.day_start or (loc.day_start if loc else None) or "05:00",
        "day_end": args.day_end or (loc.day_end if loc else None) or "23:00",
    }
    return fields, problems


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="suncalc200",
        description="200-degree rule check over Artemis viewfinder frames",
    )
    p.add_argument("paths", nargs="+", help="image files and/or folders")
    p.add_argument("--date", required=True,
                   help="SHOOT date YYYY-MM-DD (never the scout date in EXIF)")
    p.add_argument("--time", default=None,
                   help="scheduled clock time HH:MM; omit to report usable spans only")
    p.add_argument("--tz", type=float, default=None, help="local UTC offset, e.g. 3 for EEST")
    p.add_argument("--lat", type=float, default=None)
    p.add_argument("--lon", type=float, default=None)
    p.add_argument("--psa", type=float, default=None,
                   help="override the PSA bearing, true north, for every frame")
    p.add_argument("--declination", type=float, default=None,
                   help="magnetic declination, east positive (Finland approx +8 to +11)")
    p.add_argument("--mode", choices=["ext", "road"], default="ext")
    p.add_argument("--window", type=float, default=None, help="override half-width in degrees")
    p.add_argument("--locations", default=None, help="path to a locations JSON register")
    p.add_argument("--location", default=None, help="force all frames to this registered location")
    p.add_argument("--spans", action="store_true", help="also print the day's usable windows")
    p.add_argument("--day-start", default=None)
    p.add_argument("--day-end", default=None)
    p.add_argument("--min-altitude", type=float, default=0.0,
                   help="sun altitude below which the rule is reported N/A (default 0)")
    p.add_argument("--verbose", action="store_true", help="show PSA provenance per frame")
    p.add_argument("--no-banner", action="store_true",
                   help="skip OCR of the burned-in banner (EXIF and flags only)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        shoot_date = datetime.strptime(args.date, "%Y-%m-%d").date()
    except ValueError:
        print(f"error: --date must be YYYY-MM-DD, got {args.date!r}", file=sys.stderr)
        return 2

    scheduled = None
    if args.time:
        try:
            hh, mm = (int(x) for x in args.time.split(":"))
            scheduled = datetime(shoot_date.year, shoot_date.month, shoot_date.day, hh, mm)
        except ValueError:
            print(f"error: --time must be HH:MM, got {args.time!r}", file=sys.stderr)
            return 2

    register = LocationRegister()
    if args.locations:
        try:
            register = LocationRegister.load(args.locations)
        except (OSError, ValueError) as exc:
            print(f"error: could not load {args.locations}: {exc}", file=sys.stderr)
            return 2

    window = args.window
    if window is None:
        window = WINDOW_ROAD if args.mode == "road" else WINDOW_EXT

    files = collect_frames(args.paths)
    if not files:
        print("error: no images found", file=sys.stderr)
        return 2

    exit_code = 0
    for path in files:
        try:
            frame = read_frame(str(path))
        except (ExifError, OSError) as exc:
            print(f"{path.name} — UNREADABLE ({exc})")
            exit_code = 1
            continue

        banner = None
        if not args.no_banner:
            try:
                banner = read_banner(str(path))
            except BannerError as exc:
                print(f"    (banner unreadable: {exc})", file=sys.stderr)
            except Exception as exc:  # OCR is best-effort, never fatal
                print(f"    (banner read failed on {path.name}: {exc})", file=sys.stderr)

        pos = (banner.lat, banner.lon) if banner and banner.has_position else (
            (frame.lat, frame.lon) if frame.has_position else (None, None)
        )
        loc = register.get(args.location or None)
        if loc is None and pos[0] is not None:
            loc = register.nearest(pos[0], pos[1])

        fields, problems = resolve(frame, banner, loc, args)
        if problems:
            print(f"{path.name} — NEEDS INPUT: {'; '.join(problems)}")
            if frame.is_bare and (banner is None or not banner.has_position):
                print("    (no data recovered from EXIF or the banner — check the "
                      "Artemis metadata setting, or use a location register)")
            exit_code = 1
            continue

        label = path.name
        if banner is not None and banner.label():
            label = f"{path.name} [{banner.label()}]"
        elif loc is not None:
            label = f"{path.name} [{loc.name}]"

        for warning in (banner.warnings if banner else ()):
            print(f"    ! {warning}", file=sys.stderr)

        if scheduled is not None:
            verdict = check(
                fields["lat"], fields["lon"], fields["tz"], scheduled, fields["psa"],
                label=label, window=window,
                day_start=fields["day_start"], day_end=fields["day_end"],
                min_altitude=args.min_altitude, psa_source=fields["psa_source"],
                notes=fields["notes"], inside_is_pass=(args.mode != "road"),
            )
            print(verdict.compact())
            if args.verbose:
                print(f"    PSA {verdict.psa:.0f}° via {verdict.psa_source} · "
                      f"sun {verdict.altitude:.1f}°/{verdict.azimuth:.1f}° · "
                      f"{verdict.distance:.0f}° from PSA (window ±{window:.0f}°)")

        if args.spans or scheduled is None:
            spans = usable_spans(
                fields["lat"], fields["lon"], fields["tz"], shoot_date, fields["psa"],
                window=window, day_start=fields["day_start"], day_end=fields["day_end"],
                min_altitude=args.min_altitude, inside_is_pass=(args.mode != "road"),
            )
            prefix = "    usable: " if scheduled is not None else f"{label} — usable: "
            print(f"{prefix}{format_spans(spans)}")
            if args.verbose and scheduled is None:
                print(f"    PSA {fields['psa']:.0f}° via {fields['psa_source']}")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
