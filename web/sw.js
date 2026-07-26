/*
 * Offline cache.
 *
 * Strategy is NETWORK-FIRST, deliberately. An earlier version was cache-first
 * with a fixed cache name, which meant a deployed update was never seen: the
 * cache name never changed so old entries were never evicted, and every
 * request was answered from them. Freshness must not depend on remembering to
 * bump a version string.
 *
 * So: when online, always take the network answer and refresh the cache with
 * it. When offline, fall back to the last known good copy. A shoot location
 * often has no signal, so the offline path still has to work.
 *
 * BUILD is stamped with the commit SHA by .github/workflows/pages.yml. It only
 * scopes the cache name; it is not what makes updates arrive.
 */
const BUILD = '__BUILD__';
const CACHE = `suncalc200-${BUILD}`;
const ASSETS = [
  './', './index.html', './app.js', './manifest.webmanifest',
  './icon-192.png', './icon-512.png',
];

self.addEventListener('install', (ev) => {
  ev.waitUntil(
    caches.open(CACHE)
      .then((c) => c.addAll(ASSETS))
      .catch(() => {})            // a missing asset must not block activation
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (ev) => {
  ev.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (ev) => {
  const req = ev.request;
  if (req.method !== 'GET') return;
  if (new URL(req.url).origin !== self.location.origin) return;

  // cache: 'no-store' is load-bearing. Plain fetch() is still served by the
  // browser's own HTTP cache, so GitHub Pages' max-age kept handing back the
  // previous build even though this worker asks the network first.
  ev.respondWith(
    fetch(req.url, { cache: 'no-store', credentials: 'same-origin' })
      .then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
        }
        return res;
      })
      .catch(() => caches.match(req).then(
        (hit) => hit || caches.match('./index.html')
      ))
  );
});

// Lets the page ask a waiting worker to take over immediately.
self.addEventListener('message', (ev) => {
  if (ev.data === 'skipWaiting') self.skipWaiting();
});
