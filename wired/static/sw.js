/* offline: the site's files are cached on install (VERSION and SHELL filled in by `wired webapp`); Pyodide and
   PyMuPDF from jsDelivr are cached on first use (their URLs carry versions, so they never go stale) */
const VERSION = "__VERSION__", SHELL = __SHELL__;
const CACHE = "wired-" + VERSION, CDN = "wired-cdn";

self.addEventListener("install", e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(caches.keys()
  .then(ks => Promise.all(ks.filter(k => k !== CACHE && k !== CDN).map(k => caches.delete(k))))
  .then(() => self.clients.claim())));

self.addEventListener("fetch", e => {
  const r = e.request, u = new URL(r.url), own = u.origin === location.origin;
  if (r.method !== "GET" || !(own || u.hostname === "cdn.jsdelivr.net")) return;
  e.respondWith(caches.match(r, { ignoreSearch: own }).then(hit => hit || fetch(r).then(res => {
    if (!own && (res.ok || res.type === "opaque")) {   // importScripts() gets opaque responses
      const copy = res.clone();
      caches.open(CDN).then(c => c.put(r, copy));
    }
    return res;
  })));
});
