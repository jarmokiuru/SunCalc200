# SunCalc200

200-degree rule checks straight off Artemis Director's Viewfinder frames.

Point it at a folder of scout images and a shoot date; it returns the compact
verdict line from the `psa-200-rule-check` skill for each setup — `OK`,
`SHIFT to HH:MM`, or `REPLAN` — plus the day's actually-usable windows.

```
$ suncalc200 scout/ --date 2026-08-12 --tz 3 --locations locations.json --time 14:15 --spans
IMG_0001.jpeg [Location A] — OK
    usable: 09:17–14:15
IMG_0003.jpeg [Location A] — SHIFT to 14:15
    usable: 09:17–14:15
```

## Install

Python 3.10+. The rule engine itself is standard library only; reading the
burned-in banner additionally needs Pillow and `tesseract`.

```
pip install Pillow && apt-get install tesseract-ocr   # for banner reading
python3 -m suncalc200.cli --help
```

## The metadata situation — read this first

**Artemis writes nothing to EXIF. Everything is in the pixels.**

This was verified against two real exports, one saved with the project/metadata
setting on and one with it off. Their EXIF was structurally identical and
empty in both cases — 6 IFD0 entries, no GPS IFD, no timestamp, no make or
model. The setting changes what Artemis *draws*, not what it *embeds*.

So the burned-in banner is the primary source, and `banner.py` reads it:

```
top bar   Alexa Mini 2.8K 4:3 - 1.33:1 | 3° (U) 152° (SE) | Anamorphic/i 2x
footer    Example Production / Sc. 1 / Shot 12 of 96
          Example Road 1, Somewhere, 00100
          Lat: 60,1699  Lon: 24,9384  ///example.words.here
          Taken on: 25. Jul 2026 at 11.50
```

With the metadata setting on, that is everything the tool needs — position,
bearing, timestamp, and a scene/shot label — with no typing at all:

```
$ suncalc200 IMG_0002.JPG --date 2026-08-12 --tz 3 --declination 10.5 \
      --time 14:15 --spans --verbose
IMG_0002.JPG [Sc. 1 / shot 12 of 96] — OK
    PSA 162° via banner heading — magnetic 152° + +10.5° declination
    usable: 09:52–14:52
```

Turn it on with the **cogs icon on the bottom toolbar** in Artemis. Frames
saved with it off still yield a bearing and a timestamp from the top bar, but
no coordinates — supply those with `--lat/--lon` or a location register.

The EXIF reader in `exif.py` is kept because it costs nothing and would pick up
a future Artemis version, or frames from another viewfinder app, that do embed
tags. It has never yet fired on real Artemis output.

### Requirements for banner reading

Pillow and the `tesseract` binary. Both are optional — without them the tool
falls back to EXIF and flags, and `--no-banner` skips OCR explicitly.

```
pip install Pillow && apt-get install tesseract-ocr
```

## On the phone — `web/`

An installable web app (PWA) in `web/`. It does **not** use OCR: on the device
the phone already knows its GPS and compass heading, so you point the phone
where the camera will point and read the verdict. Artemis is not in the loop.

- Verdict in one word: `OK` / `SHIFT to HH:MM` / `REPLAN` / `SUN DOWN`
- A sun chart underneath it — centre is overhead, rim is the horizon. The green
  wedge is the acceptable ±45° around your PSA, the red arc outside it is
  where the sun falls behind the camera, the white spoke is where the camera
  looks, and the dotted trail is the sun's path across the day. Sun dot inside
  the green = back/side-lit.
- A day bar showing the usable spans in green with a marker at the chosen time
- **Lock PSA** freezes the current bearing so you can put the phone down
- Everything else folded into Settings
- Works offline once loaded — a service worker caches everything

### Enabling the compass

iOS grants orientation access **per page load, from a real tap** — it cannot be
pre-authorised, and an app opened from the home screen has to ask again each
time. That is why there is an "Enable compass" button rather than it starting
by itself: tap it, then allow. Requirements:

- **HTTPS.** The button reports this rather than failing silently.
- If the prompt never appears, try Settings → Safari → **Prevent Cross-Site
  Tracking** off, which is known to block the request on some iOS versions.
- If permission is granted but no heading arrives, move the phone in a figure
  of eight to calibrate the magnetometer. The app says so after 3 seconds.

You can skip the compass entirely: type a **PSA by hand** in Settings. A typed
PSA is taken as true north, so it needs no declination and outranks the
compass — leave it blank to go back to the live heading.

### Browser differences

Three incompatible mechanisms exist for reading a heading on the web, and the
app tries all of them:

| Browser | Heading | Install to home screen |
|---|---|---|
| Safari, iOS | `webkitCompassHeading`, magnetic | Yes |
| Firefox / Chrome, iOS | same — WebKit underneath | iOS 16.4+, via Share |
| Chrome / Edge, Android | `deviceorientationabsolute` | Yes |
| Firefox, Android | `deviceorientation` alpha; `absolute` not reliably set | Yes |
| Firefox, desktop | none | No — runs as an ordinary tab |

Firefox on Android reports `alpha` in the Earth's frame, so it is usable, but
it does not set the `absolute` flag dependably and does not implement
`deviceorientationabsolute` at all. A *relative* alpha is worthless against a
±45° window — tighter than before, so an uncalibrated heading matters more —
so when the app cannot confirm the heading is absolute it labels
the PSA **UNCALIBRATED** rather than quietly trusting it. Check it against a
known bearing, or type the PSA.

Desktop Firefox has no compass and cannot install PWAs, so there it is a normal
tab: type coordinates and a PSA, which works fully.

### Hosting it

Any HTTPS static host. Geolocation and the compass both require HTTPS; neither
works over plain HTTP except on `localhost`.

GitHub Pages is set up already, via `.github/workflows/pages.yml`. Pages'
"deploy from a branch" option only offers `/ (root)` or `/docs` and cannot
publish `web/`, so the workflow uploads that folder itself. It needs one
setting flipped, once:

```
Settings → Pages → Build and deployment → Source → GitHub Actions
```

After that every push touching `web/` redeploys, and the app lives at
**https://jarmokiuru.github.io/SunCalc200/**. The workflow re-runs the
Python/JavaScript cross-check first, so a drifted port fails the deploy rather
than shipping, and stamps the commit SHA into the footer so which build is on
screen is never a guess.

**Until that setting is flipped**, Pages stays in branch mode: Jekyll renders
this README at `/` and the app sits one level down at
`https://jarmokiuru.github.io/SunCalc200/web/`. That URL works and serves the
current build — it is just not the one you want to hand to anyone.

### Getting an update onto the phone

The service worker is **network-first with `cache: 'no-store'`**, so an online
reload always takes the newly deployed files and only falls back to the cache
when there is no signal. An earlier version was cache-first with a fixed cache
name, which pinned the app to whatever it first downloaded — if you are staring
at a stale build from before this fix, that is why.

Clearing a stuck install: delete the home-screen icon, then Settings → Safari →
Advanced → Website Data → remove `github.io`, then reload and re-add. Once the
fixed worker is in place, a plain reload is enough.

Then open it on the phone and use **Add to Home Screen**. On iOS the compass
needs a tap to grant permission — that is the "Enable compass" button.

### Declination on the phone

iOS Safari exposes `webkitCompassHeading`, which is **magnetic** north — native
apps get true heading from CoreLocation, but the web does not. So the app
requires a declination before it will give a verdict, matching the CLI's
refusal to guess. "Estimate for here" fills a rough Northern Europe figure,
good to a couple of degrees; verify at NOAA for anything that matters.

### Keeping the two in step

`web/app.js` re-implements `solar.py` in JavaScript. `tests/test_js_port.py`
runs both and asserts they agree to a thousandth of a degree across seven
cases — including the southern hemisphere, the equator at equinox, and
Svalbard under midnight sun — plus an exact match on usable spans. If you
change one, that test tells you when the other has drifted.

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

**True north.** Solar azimuth is true-north referenced. The banner prints no
M/T reference and EXIF headings carry a `GPSImgDirectionRef` of `T` or `M`;
anything magnetic gets `declination` added, east-positive — roughly +8° to +11°
across Finland. A magnetic heading with no declination on file is **flagged,
never guessed**, on the grounds that a wrong correction is worse than a missing
one. See [Open question](#open-question).

**Shoot date, never scout date.** The banner's `Taken on:` line, like EXIF
`DateTimeOriginal`, is when you stood in the field. `--date` is always required
and always wins; the frame's own timestamp is only ever shown as provenance.

**The compass is a default, not gospel.** Artemis's own guide warns that nearby
metal skews the phone compass. The banner heading is the starting point; `psa`
in the location register overrides it, `--psa` overrides both, and `--verbose`
prints which one was used so a bad reading is visible rather than silent. The
parser also cross-checks the numeric bearing against the printed cardinal and
warns on a mismatch, which catches an OCR digit misread.

**The window is ±45°, and inside it is the good zone.** The 200 degrees the
rule is named for is the scene's *visible area*, not the sun window. For a
given shooting time the sun has to sit within **PSA ±45° — a 90° band** — where
it is in front of the lens and behind the subject: one side about three
quarters back-lit, the other a quarter front-lit, reversing over the following
two to four hours. Beyond that band the offset is too great. Driving mode is
the exception and keeps the opposite sense — its narrow ±20° around the
direction of travel is an *exclusion* zone, because a sun that close is
straight down the lens.

A real consequence of the narrower band: at 60°N in August the sun never comes
within 59° of due north while it is up, so a **north-facing PSA has no valid
window at any hour**. Under the old ±100° that setup looked mostly fine.

**Sun below horizon.** The geometry computes happily at 01:30 and will return a
confident PASS. Below `--min-altitude` (default 0°) the answer is
`SUN DOWN (alt -42.8°, rule N/A)` instead of a verdict.

## Why `--spans`

A verdict on one clock time hides how much margin you have. With PSA 152° on
12 August the band is open 09:17–14:15 — call it five hours — and 14:15 passes
by a minute. A bare `OK` there is very different from an `OK` at noon, and only
the span shows which one you have.

Omit `--time` entirely to get spans alone, which is what you want before the
schedule is locked.

## Relationship to the skill

`suncalc200/solar.py` began as a verbatim copy of
`psa-200-rule-check/scripts/solar_position.py` — same NOAA low-precision model,
same ±100/±20/±90 conventions.

**They have since diverged, and the skill is the one that is wrong.** The
skill's `evaluate_window` still treats a sun inside the window as a FAIL, which
is backwards — that is the back-lit zone and it passes — and it still uses a
±100° half-width instead of ±45°. Until the skill's script is corrected on both
counts, chat answers from `psa-200-rule-check` will disagree with this tool.
The solar position maths is untouched and still agrees; only the window and the
pass/fail polarity differ.

## Open question

**Is the banner bearing magnetic or true?** Artemis prints no M/T reference.
The tool currently assumes magnetic and requires a `declination` before it will
produce a verdict — but the evidence leans the other way. iOS `CoreLocation`
gives an app both `magneticHeading` and `trueHeading`, and `trueHeading`
resolves whenever location services are on. Artemis plainly has location; it
prints your coordinates in the footer. So it is probably printing **true**
heading, which would make `--declination 0` correct for banner-derived PSAs.

This matters: if the assumption is wrong, every verdict is off by ~10° in the
same direction on every frame, which flips answers at the edge of the window.
Settling it takes one frame shot along a known bearing — a straight road you
can check on a map — comparing what Artemis prints against true.

Note this is a question about the *banner* only. The PWA's live compass is
unambiguously magnetic, and always needs a declination.

## Not done yet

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

35 tests. The solar model is checked against known geometry (peak altitude due
south, midsummer altitude at 60.17°N ≈ 53.3°), the EXIF parser against
hand-assembled JPEG bytes, the banner parser against OCR output captured from
real exports, and every reported span is re-verified minute-by-
minute to contain no failing or dark time. The JavaScript port is cross-checked
against the Python on every run.
