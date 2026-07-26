/*
 * SunCalc200 — 200-degree rule, on the device.
 *
 * The solar model is a direct port of suncalc200/solar.py, which is itself a
 * verbatim copy of the psa-200-rule-check skill's script. Keep the three in
 * step: NOAA low-precision solar position, azimuth clockwise from TRUE north.
 */

'use strict';

// Stamped with the commit SHA by .github/workflows/pages.yml; stays literal on
// a branch-mode deploy, which is what "dev" in the footer means. Shown in the
// UI so which build is on screen is never a guess.
const BUILD = '__BUILD__';

const WINDOW_EXT = 45;
const WINDOW_ROAD = 20;

/* ---------------------------------------------------------------- solar --- */

function julianDay(y, mo, d, h, mi, s) {
  if (mo <= 2) { y -= 1; mo += 12; }
  const a = Math.floor(y / 100);
  const b = 2 - a + Math.floor(a / 4);
  const dayFrac = d + (h + mi / 60 + s / 3600) / 24;
  return Math.floor(365.25 * (y + 4716)) + Math.floor(30.6001 * (mo + 1))
    + dayFrac + b - 1524.5;
}

/** Returns {altitude, azimuth} in degrees for a LOCAL date/time. */
function solarPosition(lat, lon, tz, year, month, day, hour, minute, second = 0) {
  const local = Date.UTC(year, month - 1, day, hour, minute, second);
  const utc = new Date(local - tz * 3600 * 1000);

  const jd = julianDay(utc.getUTCFullYear(), utc.getUTCMonth() + 1, utc.getUTCDate(),
    utc.getUTCHours(), utc.getUTCMinutes(), utc.getUTCSeconds());
  const t = (jd - 2451545.0) / 36525.0;

  const l0 = mod360(280.46646 + t * (36000.76983 + t * 0.0003032));
  const m = 357.52911 + t * (35999.05029 - 0.0001537 * t);
  const mRad = rad(m);
  const e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t);

  const c = Math.sin(mRad) * (1.914602 - t * (0.004817 + 0.000014 * t))
    + Math.sin(2 * mRad) * (0.019993 - 0.000101 * t)
    + Math.sin(3 * mRad) * 0.000289;

  const trueLong = l0 + c;
  const omega = 125.04 - 1934.136 * t;
  const lambdaApp = trueLong - 0.00569 - 0.00478 * Math.sin(rad(omega));
  const lambdaRad = rad(lambdaApp);

  const seconds = 21.448 - t * (46.815 + t * (0.00059 - t * 0.001813));
  const eps0 = 23 + (26 + seconds / 60) / 60;
  const eps = eps0 + 0.00256 * Math.cos(rad(omega));
  const epsRad = rad(eps);

  const declRad = Math.asin(Math.sin(epsRad) * Math.sin(lambdaRad));

  const y2 = Math.pow(Math.tan(epsRad / 2), 2);
  const l0Rad = rad(l0);
  const eqtime = 4 * deg(
    y2 * Math.sin(2 * l0Rad)
    - 2 * e * Math.sin(mRad)
    + 4 * e * y2 * Math.sin(mRad) * Math.cos(2 * l0Rad)
    - 0.5 * y2 * y2 * Math.sin(4 * l0Rad)
    - 1.25 * e * e * Math.sin(2 * mRad)
  );

  const timeOffset = eqtime + 4 * lon - 60 * tz;
  const tst = hour * 60 + minute + second / 60 + timeOffset;

  let ha = tst / 4 - 180;
  if (ha < -180) ha += 360;

  const latRad = rad(lat);
  const haRad = rad(ha);

  let cosZenith = Math.sin(latRad) * Math.sin(declRad)
    + Math.cos(latRad) * Math.cos(declRad) * Math.cos(haRad);
  cosZenith = Math.max(-1, Math.min(1, cosZenith));
  const zenith = deg(Math.acos(cosZenith));
  const altitude = 90 - zenith;

  const zenithRad = rad(zenith);
  let azimuth;
  if (Math.abs(Math.sin(zenithRad)) < 1e-6) {
    azimuth = 180;
  } else {
    let cosAz = (Math.sin(latRad) * Math.cos(zenithRad) - Math.sin(declRad))
      / (Math.cos(latRad) * Math.sin(zenithRad));
    cosAz = Math.max(-1, Math.min(1, cosAz));
    const azAcos = deg(Math.acos(cosAz));
    azimuth = ha > 0 ? mod360(azAcos + 180) : mod360(540 - azAcos);
  }
  return { altitude, azimuth };
}

const rad = (d) => (d * Math.PI) / 180;
const deg = (r) => (r * 180) / Math.PI;
const mod360 = (x) => ((x % 360) + 360) % 360;

function angularDistance(a, b) {
  const d = Math.abs(a - b) % 360;
  return Math.min(d, 360 - d);
}

/* ----------------------------------------------------------------- rule --- */

/**
 * PSA is where the camera looks. For a given shooting time the sun must sit
 * within psa +/- 45 — a 90 degree band — where it is in front of the camera
 * and behind the subject: back- or side-lit. Beyond that the offset is too
 * great and the subject goes front-lit. The 200 degrees the rule is named for
 * is the scene's visible area, not this window.
 * Driving mode inverts the sense: its narrow +/-20 is an exclusion zone.
 */
function evaluate(lat, lon, tz, when, psa, windowDeg, minAltitude, insideIsPass = true) {
  const { altitude, azimuth } = solarPosition(
    lat, lon, tz, when.getFullYear(), when.getMonth() + 1, when.getDate(),
    when.getHours(), when.getMinutes()
  );
  const distance = angularDistance(azimuth, psa);
  if (altitude < minAltitude) {
    return { status: 'SUN DOWN', altitude, azimuth, distance };
  }
  const inside = distance <= windowDeg;
  const status = inside === insideIsPass ? 'PASS' : 'FAIL';
  return { status, altitude, azimuth, distance };
}

/** Contiguous windows on `day` where the sun is up and the rule passes. */
function usableSpans(lat, lon, tz, day, psa, windowDeg, minAltitude,
                     dayStart = '05:00', dayEnd = '23:00', insideIsPass = true) {
  const [sh, sm] = dayStart.split(':').map(Number);
  const [eh, em] = dayEnd.split(':').map(Number);
  const cursor = new Date(day.getFullYear(), day.getMonth(), day.getDate(), sh, sm);
  const stop = new Date(day.getFullYear(), day.getMonth(), day.getDate(), eh, em);

  const spans = [];
  let openAt = null;
  let lastOk = null;

  while (cursor <= stop) {
    const r = evaluate(lat, lon, tz, cursor, psa, windowDeg, minAltitude, insideIsPass);
    const ok = r.status === 'PASS';
    if (ok && openAt === null) openAt = new Date(cursor);
    else if (!ok && openAt !== null) { spans.push([openAt, lastOk]); openAt = null; }
    if (ok) lastOk = new Date(cursor);
    cursor.setMinutes(cursor.getMinutes() + 1);
  }
  if (openAt !== null && lastOk !== null) spans.push([openAt, lastOk]);
  return spans;
}

function nearestUsable(spans, ref) {
  if (!spans.length) return null;
  const candidates = spans.flat();
  return candidates.reduce((best, dt) =>
    Math.abs(dt - ref) < Math.abs(best - ref) ? dt : best);
}

/**
 * Rough magnetic declination for Northern Europe, epoch ~2026.
 * A convenience only: good to a couple of degrees across Finland and Sweden,
 * meaningless elsewhere. Always overridable, and labelled as an estimate.
 */
function estimateDeclination(lat, lon) {
  if (lat < 55 || lat > 71 || lon < 18 || lon > 32) return null;
  return Math.round((6.0 + 0.42 * (lon - 21) + 0.30 * (lat - 60)) * 10) / 10;
}

/* ----------------------------------------------------------- dial chart --- */

const DIAL = { cx: 110, cy: 112, r: 86 };

/**
 * Polar projection: bearing clockwise from north, radius by zenith distance.
 * Centre of the dial is straight overhead, the rim is the horizon — so the
 * sun's plotted distance from the middle reads as "how low it is".
 */
function polar(bearing, altitude) {
  const t = rad(bearing);
  const rr = DIAL.r * Math.max(0, Math.min(1, (90 - altitude) / 90));
  return [DIAL.cx + rr * Math.sin(t), DIAL.cy - rr * Math.cos(t)];
}

const rim = (bearing) => polar(bearing, 0);

function svgEl(name, attrs) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', name);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

/** Pie slice covering PSA ± window — the back/side-lit azimuths that pass. */
function windowWedgePath(psa, windowDeg) {
  const [x1, y1] = rim(psa - windowDeg);
  const [x2, y2] = rim(psa + windowDeg);
  const largeArc = windowDeg * 2 > 180 ? 1 : 0;
  return `M ${DIAL.cx} ${DIAL.cy} L ${x1} ${y1} `
       + `A ${DIAL.r} ${DIAL.r} 0 ${largeArc} 1 ${x2} ${y2} Z`;
}

/** The rim arc outside the window — sun behind camera, front-lit. */
function outsideArcPath(psa, windowDeg) {
  const [x1, y1] = rim(psa + windowDeg);
  const [x2, y2] = rim(psa - windowDeg);
  const sweep = 360 - windowDeg * 2;
  const largeArc = sweep > 180 ? 1 : 0;
  return `M ${x1} ${y1} A ${DIAL.r} ${DIAL.r} 0 ${largeArc} 1 ${x2} ${y2}`;
}

function drawDial(psa, windowDeg, sun, day, lat, lon, tz) {
  const svg = $('dial');
  while (svg.firstChild) svg.removeChild(svg.firstChild);

  svg.appendChild(svgEl('circle', { class: 'rim', cx: DIAL.cx, cy: DIAL.cy, r: DIAL.r }));
  svg.appendChild(svgEl('circle', { class: 'rim', cx: DIAL.cx, cy: DIAL.cy, r: DIAL.r / 2 }));

  if (psa !== null) {
    svg.appendChild(svgEl('path', { class: 'good', d: windowWedgePath(psa, windowDeg) }));
    svg.appendChild(svgEl('path', { class: 'goodEdge', d: windowWedgePath(psa, windowDeg) }));
    svg.appendChild(svgEl('path', { class: 'bad', d: outsideArcPath(psa, windowDeg) }));
  }

  // Compass letters just outside the rim.
  for (const [label, bearing] of [['N', 0], ['E', 90], ['S', 180], ['W', 270]]) {
    const t = rad(bearing);
    const rr = DIAL.r + 12;
    const el = svgEl('text', {
      class: 'card',
      x: DIAL.cx + rr * Math.sin(t),
      y: DIAL.cy - rr * Math.cos(t) + 3,
    });
    el.textContent = label;
    svg.appendChild(el);
  }

  // The sun's track across the chosen day, above the horizon only.
  if (lat !== null && lon !== null) {
    for (let m = 0; m < 24 * 60; m += 12) {
      const p = solarPosition(lat, lon, tz, day.getFullYear(), day.getMonth() + 1,
        day.getDate(), Math.floor(m / 60), m % 60);
      if (p.altitude < 0) continue;
      const [x, y] = polar(p.azimuth, p.altitude);
      svg.appendChild(svgEl('circle', { class: 'track', cx: x, cy: y, r: 1.3 }));
    }
  }

  // PSA: a spoke from the centre out to the rim, where the camera looks.
  if (psa !== null) {
    const [px, py] = rim(psa);
    svg.appendChild(svgEl('line', {
      class: 'psaLine', x1: DIAL.cx, y1: DIAL.cy, x2: px, y2: py,
    }));
  }

  // The sun itself.
  if (sun && sun.altitude >= 0) {
    const [sx, sy] = polar(sun.azimuth, sun.altitude);
    svg.appendChild(svgEl('circle', { class: 'sunRing', cx: sx, cy: sy, r: 9 }));
    svg.appendChild(svgEl('circle', { class: 'sunDot', cx: sx, cy: sy, r: 5.5 }));
  }
}

/* -------------------------------------------------------- day timeline --- */

function drawTimeline(spans, when, dayStart, dayEnd) {
  const bar = $('tlBar');
  while (bar.firstChild) bar.removeChild(bar.firstChild);

  const [sh, sm] = dayStart.split(':').map(Number);
  const [eh, em] = dayEnd.split(':').map(Number);
  const lo = sh * 60 + sm;
  const hi = eh * 60 + em;
  const span = Math.max(1, hi - lo);
  const pct = (mins) => ((mins - lo) / span) * 100;

  for (const [s, e] of spans) {
    const a = pct(s.getHours() * 60 + s.getMinutes());
    const b = pct(e.getHours() * 60 + e.getMinutes());
    const el = document.createElement('div');
    el.className = 'tlSpan';
    el.style.left = `${Math.max(0, a)}%`;
    el.style.width = `${Math.max(0.6, Math.min(100, b) - Math.max(0, a))}%`;
    bar.appendChild(el);
  }

  const nowPct = pct(when.getHours() * 60 + when.getMinutes());
  if (nowPct >= 0 && nowPct <= 100) {
    const marker = document.createElement('div');
    marker.className = 'tlNow';
    marker.style.left = `calc(${nowPct}% - 1px)`;
    bar.appendChild(marker);
  }

  $('tlA').textContent = dayStart;
  $('tlB').textContent = dayEnd;
}

/* -------------------------------------------------------------- helpers --- */

const hhmm = (d) => d.toTimeString().slice(0, 5);
const fmtSpans = (spans) => spans.length
  ? spans.map(([s, e]) => `${hhmm(s)}–${hhmm(e)}`).join(', ')
  : 'no usable window';

const $ = (id) => document.getElementById(id);

/* ---------------------------------------------------------------- state --- */

const state = {
  lat: null, lon: null, tz: -new Date().getTimezoneOffset() / 60,
  heading: null,        // live magnetic heading from the device
  headingSource: null,  // 'device compass' | 'uncalibrated' | null
  psa: null,            // locked PSA, true north
  psaLocked: false,
  manualPsa: null,      // typed PSA, true north — outranks everything
  declination: null,
  mode: 'ext',
  compassOn: false,
  accuracy: null,
};

/* ------------------------------------------------------------- compass --- */

/**
 * iOS grants motion/orientation access per page load, from a real tap — there
 * is no way to pre-authorise it, and an app launched from the home screen has
 * to ask again each time it is opened. Hence a button rather than doing this
 * automatically on load.
 */
async function enableCompass() {
  const DOE = window.DeviceOrientationEvent;
  if (!DOE) { setNote('This browser exposes no compass.'); return; }

  if (!window.isSecureContext) {
    setNote('The compass needs HTTPS. Open the https:// address, not http://.');
    return;
  }

  if (typeof DOE.requestPermission === 'function') {
    let res;
    try {
      res = await DOE.requestPermission();
    } catch (err) {
      setNote('Permission request failed — it must come from a tap. ' + err.message);
      return;
    }
    if (res !== 'granted') {
      setNote('Compass denied. Reopen the app and allow it, or check '
            + 'Settings → Safari → Prevent Cross-Site Tracking (off).');
      return;
    }
  }

  // Both events: Chrome/Edge fire the absolute one, Firefox and WebKit the
  // plain one. Whichever arrives is handled the same way.
  if ('ondeviceorientationabsolute' in window) {
    window.addEventListener('deviceorientationabsolute', onOrientation, true);
  }
  window.addEventListener('deviceorientation', onOrientation, true);
  state.compassOn = true;
  setNote('');

  // If nothing arrives, the listener attached but the sensor is silent.
  setTimeout(() => {
    if (state.heading === null) {
      setNote('No compass data arriving. Move the phone in a figure of eight '
            + 'to calibrate, or type a PSA in Settings.');
    }
  }, 3000);

  render();
}

/**
 * Heading, from whichever of three mutually incompatible mechanisms exists:
 *
 *   webkitCompassHeading   WebKit only (Safari, and Firefox/Chrome on iOS,
 *                          which are WKWebView underneath). Magnetic north.
 *   deviceorientationabsolute  Chrome/Edge on Android. Not in Firefox.
 *   deviceorientation alpha    Firefox on Android reports alpha in the Earth's
 *                          frame, so it is usable — but `absolute` is not
 *                          reliably set, and a relative alpha is worthless for
 *                          this rule, so the source is recorded and shown.
 *
 * Every device heading is treated as magnetic and requires a declination. A
 * manually entered PSA is treated as true and bypasses it.
 */
function onOrientation(ev) {
  let h = null;
  let source = null;

  if (typeof ev.webkitCompassHeading === 'number') {
    h = ev.webkitCompassHeading;
    state.accuracy = ev.webkitCompassAccuracy;
    source = 'device compass';
  } else if (typeof ev.alpha === 'number') {
    h = mod360(360 - ev.alpha);
    source = (ev.absolute || ev.type === 'deviceorientationabsolute')
      ? 'device compass'
      : 'uncalibrated';
  }

  if (h !== null) {
    state.heading = mod360(h);
    state.headingSource = source;
    render();
  }
}

function locate() {
  if (!navigator.geolocation) { setNote('No geolocation on this device.'); return; }
  setNote('Locating…');
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      state.lat = pos.coords.latitude;
      state.lon = pos.coords.longitude;
      $('lat').value = state.lat.toFixed(5);
      $('lon').value = state.lon.toFixed(5);
      if (state.declination === null) {
        const est = estimateDeclination(state.lat, state.lon);
        if (est !== null) { $('dec').placeholder = `≈ ${est} (estimate)`; }
      }
      setNote('');
      render();
    },
    (err) => setNote('Location failed: ' + err.message),
    { enableHighAccuracy: true, timeout: 15000 }
  );
}

/* --------------------------------------------------------------- render --- */

function setNote(text) { $('note').textContent = text; }

/**
 * The PSA actually used, in TRUE degrees.
 * Precedence: typed by hand > locked > live device heading.
 * A typed PSA is taken as true north already, so no declination is applied —
 * that is the path that works in any browser, compass or not.
 */
function currentPsa() {
  if (state.manualPsa !== null) return state.manualPsa;
  if (state.psaLocked && state.psa !== null) return state.psa;
  if (state.heading === null) return null;
  if (state.declination === null) return null;
  return mod360(state.heading + state.declination);
}

function psaSourceLabel() {
  if (state.manualPsa !== null) return 'typed, true north';
  if (state.psaLocked) return 'locked';
  if (state.heading === null) return 'no heading';
  return state.headingSource === 'uncalibrated'
    ? 'device, UNCALIBRATED — verify or type it'
    : 'device compass + declination';
}

function render() {
  const windowDeg = state.mode === 'road' ? WINDOW_ROAD : WINDOW_EXT;
  const dayStart = $('dayStart').value || '05:00';
  const dayEnd = $('dayEnd').value || '23:00';

  const [y, mo, d] = $('date').value.split('-').map(Number);
  const [h, mi] = $('time').value.split(':').map(Number);
  const when = new Date(y, mo - 1, d, h, mi);

  const psa = currentPsa();
  $('lockBtn').textContent = state.psaLocked ? 'Unlock PSA' : 'Lock PSA';
  $('lockBtn').setAttribute('aria-pressed', String(state.psaLocked));
  $('enable').hidden = state.compassOn;

  $('psaReadout').textContent = [
    state.heading === null ? 'Heading —' : `Heading ${state.heading.toFixed(0)}°`,
    psa === null ? 'PSA —' : `PSA ${psa.toFixed(0)}° true`,
    psaSourceLabel(),
  ].join(' · ');

  const missing = [];
  if (state.lat === null || state.lon === null) missing.push('a location');
  if (psa === null) {
    // A typed PSA needs no declination, so only ask for what is actually
    // blocking: the heading path needs both, the typed path needs neither.
    if (state.heading === null) missing.push('a PSA (compass or typed)');
    else if (state.declination === null) missing.push('a declination');
  }

  const sun = (state.lat !== null && state.lon !== null)
    ? solarPosition(state.lat, state.lon, state.tz, y, mo, d, h, mi)
    : null;

  drawDial(psa, windowDeg, sun, when, state.lat, state.lon, state.tz);

  if (missing.length) {
    setVerdict('—', `Need ${missing.join(' and ')}`, 'idle');
    drawTimeline([], when, dayStart, dayEnd);
    $('spans').textContent = '';
    return;
  }

  const insideIsPass = state.mode !== 'road';
  const r = evaluate(state.lat, state.lon, state.tz, when, psa, windowDeg, 0, insideIsPass);
  const spans = usableSpans(state.lat, state.lon, state.tz, when, psa, windowDeg, 0,
    dayStart, dayEnd, insideIsPass);

  if (r.status === 'SUN DOWN') {
    setVerdict('SUN DOWN', `Sun ${Math.abs(r.altitude).toFixed(0)}° below the horizon — rule N/A`, 'down');
  } else if (r.status === 'PASS') {
    setVerdict('OK', insideIsPass
      ? `Sun ${r.distance.toFixed(0)}° off PSA — back/side-lit`
      : `Sun ${r.distance.toFixed(0)}° off the road — clear of the lens`, 'ok');
  } else {
    const shift = nearestUsable(spans, when);
    if (shift) {
      setVerdict(`SHIFT to ${hhmm(shift)}`,
        insideIsPass
          ? `Sun ${r.distance.toFixed(0)}° off PSA — behind camera, front-lit`
          : `Sun ${r.distance.toFixed(0)}° off the road — straight down the lens`, 'shift');
    } else {
      setVerdict('REPLAN', 'No time in the shoot day clears it', 'replan');
    }
  }

  drawTimeline(spans, when, dayStart, dayEnd);
  $('spans').textContent = fmtSpans(spans);
}

function setVerdict(text, detail, cls) {
  const el = $('verdict');
  el.textContent = text;
  el.className = cls;
  $('detail').textContent = detail;
}

/* ----------------------------------------------------------------- init --- */

function init() {
  const now = new Date();
  $('date').value = now.toISOString().slice(0, 10);
  $('time').value = hhmm(now);
  $('tz').value = state.tz;

  $('enable').addEventListener('click', enableCompass);
  $('locateBtn').addEventListener('click', locate);
  $('lockBtn').addEventListener('click', () => {
    if (state.psaLocked) { state.psaLocked = false; }
    else {
      const p = currentPsa();
      if (p === null) { setNote('Need a heading and a declination before locking.'); return; }
      state.psa = p; state.psaLocked = true;
    }
    render();
  });

  $('estBtn').addEventListener('click', () => {
    if (state.lat === null) { setNote('Get a location first.'); return; }
    const est = estimateDeclination(state.lat, state.lon);
    if (est === null) { setNote('No estimate outside Northern Europe — look it up at NOAA.'); return; }
    $('dec').value = est;
    state.declination = est;
    setNote(`Declination set to an estimate of ${est}°. Verify at NOAA for real work.`);
    render();
  });

  for (const id of ['date', 'time', 'dayStart', 'dayEnd']) {
    $(id).addEventListener('change', render);
  }
  $('dec').addEventListener('input', (e) => {
    const v = parseFloat(e.target.value);
    state.declination = Number.isFinite(v) ? v : null;
    render();
  });
  $('psaInput').addEventListener('input', (e) => {
    const v = parseFloat(e.target.value);
    state.manualPsa = Number.isFinite(v) ? mod360(v) : null;
    render();
  });
  for (const key of ['lat', 'lon', 'tz']) {
    $(key).addEventListener('input', (e) => {
      const v = parseFloat(e.target.value);
      state[key] = Number.isFinite(v) ? v : null;
      render();
    });
  }
  $('mode').addEventListener('change', (e) => { state.mode = e.target.value; render(); });

  const stamped = !BUILD.startsWith('__');
  $('build').textContent = stamped ? `build ${BUILD.slice(0, 7)}` : 'dev build';

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('sw.js').then((reg) => {
      reg.addEventListener('updatefound', () => {
        const sw = reg.installing;
        if (!sw) return;
        sw.addEventListener('statechange', () => {
          // A new build is ready and an old worker is still serving pages.
          if (sw.state === 'installed' && navigator.serviceWorker.controller) {
            setNote('New version installed — reopen the app to use it.');
          }
        });
      });
      reg.update().catch(() => {});
    }).catch(() => {});
  }
  render();
}

// Guarded so the module can be required by the cross-check test under node,
// where there is no DOM to bind to.
if (typeof document !== 'undefined') {
  document.addEventListener('DOMContentLoaded', init);
}

if (typeof module !== 'undefined') {
  module.exports = { solarPosition, angularDistance, evaluate, usableSpans, estimateDeclination };
}
