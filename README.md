# SunCalc200

200-degree rule checks straight off Artemis Director's Viewfinder frames.

Point it at a folder of scout images and a shoot date; it returns the compact
verdict line from the `psa-200-rule-check` skill for each setup — `OK`,
`SHIFT to HH:MM`, or `REPLAN` — plus the day's actually-usable windows.

```
$ suncalc200 scout/ --date 2026-08-12 --tz 3 --locations locations.json --time 14:15 --spans
IMG_0001.jpeg [Location A] — OK
    usable: 05:25–14:38
IMG_0003.jpeg [Location A] — SHIFT to 15:10
    usable: 15:10–20:44
```

## Install

Nothing to install. Python 3.10+, standard library only.

```
python3 -m suncalc200.cli --help
```

## The metadata situation — read this first

Artemis can write GPS, compass heading, tilt, focal length and timestamp into
EXIF when you save a frame — but **it is a setting, and it is not on by
default.** A saved frame is a composite Artemis renders itself (banner, notes
box, footer), so it carries only what the app deliberately writes. A frame
saved with metadata off reports:

```
IMG_0001.jpeg — NEEDS INPUT: no GPS (...); no PSA (...)
    (this file carries no EXIF at all — check the Artemis metadata setting
     and iOS Location Services, or use a location register)
```

Three things to get right, in order:

1. **Turn the metadata setting on in Artemis** — cogs icon on the bottom
   toolbar, which controls inclusion of GPS, compass, camera and lens info.
2. **Grant iOS Location Services** — Settings → Privacy → Location Services →
   Artemis → While Using. The in-app toggle cannot produce GPS *or* heading
   without it; iOS gates the magnetometer behind the same permission.
3. **Move files off the device intact** — AirDrop, cable, or Files. Chat apps
   and anything that re-encodes will strip whatever Artemis did write.

Failing all that, keep a **location register** (below). GPS and PSA are
properties of the *location*, not the frame; once recorded they work for every
setup there regardless of what the files carry.

The burned-in banner along the top of the frame — `14° (U) 305° (NW)` — always
survives, because it is pixels. Reading it is not implemented yet; see
[Not done yet](#not-done-yet).

## Location register

Plain JSON, meant to live in the production folder. See
`locations.example.json`.

```json
{
  "Location A": {
    "lat": 60.1699, "lon": 24.9384, "tz": 3,
    "declination": 10.5,
    "psa": 305,
    "note": "PSA measured with handheld compass at the gate, not the phone"
  }
}
```

Frames match a location by an explicit `--location`, or automatically by the
nearest registered GPS position within 2 km.

## Four decisions this encodes

**True north.** Solar azimuth is true-north referenced. EXIF headings carry a
`GPSImgDirectionRef` of `T` (true) or `M` (magnetic); magnetic ones get
`declination` added, east-positive — roughly +8° to +11° across Finland. A
magnetic heading with no declination on file is **flagged, never guessed**, on
the grounds that a wrong correction is worse than a missing one.

**Shoot date, never scout date.** `DateTimeOriginal` is when you stood in the
field. `--date` is always required and always wins; the EXIF timestamp is only
ever shown as provenance.

**The compass is a default, not gospel.** Artemis's own guide warns that nearby
metal skews the phone compass. The EXIF heading is the starting point; `psa` in
the location register overrides it, `--psa` overrides both, and `--verbose`
prints which one was used so a bad reading is visible rather than silent.

**Sun below horizon.** The geometry computes happily at 01:30 and will return a
confident PASS. Below `--min-altitude` (default 0°) the answer is
`SUN DOWN (alt -42.8°, rule N/A)` instead of a verdict.

## Why `--spans`

A verdict on one clock time hides how much margin you have. In the example
above, 14:15 passes — at 108° from PSA against a ±100° window. The window shuts
at 14:38. Twenty-three minutes of margin is a different conversation from a
comfortable pass, and only the span shows it.

Omit `--time` entirely to get spans alone, which is what you want before the
schedule is locked.

## Relationship to the skill

`suncalc200/solar.py` is a verbatim copy of
`psa-200-rule-check/scripts/solar_position.py` — same NOAA low-precision model,
same `evaluate_window`, same ±100/±20/±90 conventions, so chat answers and CLI
answers cannot disagree about geometry.

It is a copy, not a link. If the skill's script changes, re-copy it. Everything
this repo adds sits in `rule.py` on top of that unchanged core.

## Not done yet

- **Banner OCR.** Bearing, tilt, focal length, camera, format and timestamp are
  all burned into the frame in fixed positions against high-contrast bars. That
  is the robust path for stripped files — GPS is the one thing the banner never
  contains.
- **Schedule cross-check.** The skill requires a `SHIFT` to be checked against
  the day's other locked commitments before it is handed over. This tool only
  knows sun geometry; it will suggest 15:10 without knowing 2nd unit has the
  location until 15:45. Keep doing that check.
- **`--mode inverse` / `--mode blackout`.** The skill's INT modes; only `ext`
  and `road` are wired up here.

## Tests

```
python3 -m unittest discover -s tests
```

19 tests. The solar model is checked against known geometry (peak altitude due
south, midsummer altitude at 61.5°N ≈ 51.9°), the EXIF parser against
hand-assembled JPEG bytes, and every reported span is re-verified minute-by-
minute to contain no failing or dark time.
