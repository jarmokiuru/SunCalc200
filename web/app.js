/*
 * SunCalc200 — 200-degree rule, on the device.
 *
 * The solar model is a direct port of suncalc200/solar.py, which is itself a
 * verbatim copy of the psa-200-rule-check skill's script. Keep the three in
 * step: NOAA low-precision solar position, azimuth clockwise from TRUE north.
 */

'use strict';

const WINDOW_EXT = 100;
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

function evaluate(lat, lon, tz, when, psa, windowDeg, minAltitude) {
  const { altitude, azimuth } = solarPosition(
    lat, lon, tz, when.getFullYear(), when.getMonth() + 1, when.getDate(),
    when.getHours(), when.getMinutes()
  );
  const distance = angularDistance(azimuth, psa);
  if (altitude < minAltitude) {
    return { status: 'SUN DOWN', altitude, azimuth, distance };
  }
  const status = distance <= windowDeg ? 'FAIL' : 'PASS';
  return { status, altitude, azimuth, distance };
}

/** Contiguous windows on `day` where the sun is up and the rule passes. */
function usableSpans(lat, lon, tz, day, psa, windowDeg, minAltitude,
                     dayStart = '05:00', dayEnd = '23:00') {
  const [sh, sm] = dayStart.split(':').map(Number);
  const [eh, em] = dayEnd.split(':').map(Number);
  const cursor = new Date(day.getFullYear(), day.getMonth(), day.getDate(), sh, sm);
  const stop = new Date(day.getFullYear(), day.getMonth(), day.getDate(), eh, em);

  const spans = [];
  let openAt = null;
  let lastOk = null;

  while (cursor <= stop) {
    const r = evaluate(lat, lon, tz, cursor, psa, windowDeg, minAltitude);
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
  psa: null,            // locked PSA, true north
  psaLocked: false,
  declination: null,
  mode: 'ext',
  compassOn: false,
  accuracy: null,
};

/* ------------------------------------------------------------- compass --- */

async function enableCompass() {
  const DOE = window.DeviceOrientationEvent;
  if (!DOE) { setNote('This device exposes no compass to the browser.'); return; }

  if (typeof DOE.requestPermission === 'function') {
    try {
      const res = await DOE.requestPermission();
      if (res !== 'granted') { setNote('Compass permission denied.'); return; }
    } catch (err) {
      setNote('Compass needs HTTPS and a tap to enable. ' + err.message);
      return;
    }
  }
  window.addEventListener('deviceorientation', onOrientation, true);
  state.compassOn = true;
  $('enable').hidden = true;
  render();
}

function onOrientation(ev) {
  // iOS: webkitCompassHeading is degrees from MAGNETIC north.
  // Others: alpha is counter-clockwise from an arbitrary or true-north origin.
  let h = null;
  if (typeof ev.webkitCompassHeading === 'number') {
    h = ev.webkitCompassHeading;
    state.accuracy = ev.webkitCompassAccuracy;
  } else if (typeof ev.alpha === 'number') {
    h = ev.absolute ? mod360(360 - ev.alpha) : null;
  }
  if (h !== null) { state.heading = mod360(h); render(); }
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

function currentPsa() {
  if (state.psaLocked && state.psa !== null) return state.psa;
  if (state.heading === null) return null;
  if (state.declination === null) return null;
  return mod360(state.heading + state.declination);
}

function render() {
  const dateStr = $('date').value;
  const timeStr = $('time').value;
  const windowDeg = state.mode === 'road' ? WINDOW_ROAD : WINDOW_EXT;

  $('heading').textContent = state.heading === null
    ? '—' : `${state.heading.toFixed(0)}° magnetic`;

  const psa = currentPsa();
  $('psa').textContent = psa === null ? '—' : `${psa.toFixed(0)}° true`;
  $('lockBtn').textContent = state.psaLocked ? 'Unlock PSA' : 'Lock PSA';

  const missing = [];
  if (state.lat === null || state.lon === null) missing.push('location');
  if (state.declination === null) missing.push('declination');
  if (psa === null && !missing.includes('declination')) missing.push('heading');

  if (missing.length) {
    showVerdict('—', `Need ${missing.join(' and ')}`, 'idle');
    $('spans').textContent = '';
    return;
  }

  const [y, mo, d] = dateStr.split('-').map(Number);
  const [h, mi] = timeStr.split(':').map(Number);
  const when = new Date(y, mo - 1, d, h, mi);

  const r = evaluate(state.lat, state.lon, state.tz, when, psa, windowDeg, 0);
  const spans = usableSpans(state.lat, state.lon, state.tz, when, psa, windowDeg, 0,
    $('dayStart').value || '05:00', $('dayEnd').value || '23:00');

  let verdict, detail, cls;
  if (r.status === 'SUN DOWN') {
    verdict = 'SUN DOWN';
    detail = `Sun is ${r.altitude.toFixed(1)}° below the horizon — rule N/A`;
    cls = 'down';
  } else if (r.status === 'PASS') {
    verdict = 'OK';
    detail = `${r.distance.toFixed(0)}° off PSA — outside the ±${windowDeg}° window`;
    cls = 'ok';
  } else {
    const shift = nearestUsable(spans, when);
    if (shift) {
      verdict = `SHIFT to ${hhmm(shift)}`;
      detail = `${r.distance.toFixed(0)}° off PSA — inside the ±${windowDeg}° window`;
      cls = 'shift';
    } else {
      verdict = 'REPLAN';
      detail = 'No time in the shoot day clears it';
      cls = 'replan';
    }
  }

  showVerdict(verdict, detail, cls);
  $('sun').textContent =
    `Sun ${r.altitude.toFixed(1)}° alt / ${r.azimuth.toFixed(0)}° az`;
  $('spans').textContent = `Usable: ${fmtSpans(spans)}`;
}

function showVerdict(text, detail, cls) {
  const card = $('verdict');
  card.textContent = text;
  card.className = `verdict ${cls}`;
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
  for (const key of ['lat', 'lon', 'tz']) {
    $(key).addEventListener('input', (e) => {
      const v = parseFloat(e.target.value);
      state[key] = Number.isFinite(v) ? v : null;
      render();
    });
  }
  $('mode').addEventListener('change', (e) => { state.mode = e.target.value; render(); });

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('sw.js').catch(() => {});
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
