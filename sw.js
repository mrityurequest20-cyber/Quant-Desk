// MarketLens as an installed app: this service worker lets the app open in its own window and still show the last
// build when the network is gone. Three rules, in this order:
//   1. Only the app's own files under its scope (/lens/) are ever touched. The live relay (/live/*, /news/* ...) and
//      anything sent with a key (an Authorization header) go straight to the network and are NEVER stored: live quotes
//      and the private key do not end up in a cache on the device.
//   2. The page, scripts, styles and data are network-first: today's build always wins; the stored copy is only the
//      fallback when offline (the page says how old its data is, as it always does).
//   3. The chart library and the icons, which change only with a release, are cache-first.
const VERSION = "marketlens-v1";
const SCOPE = new URL("./", self.location).pathname;           // "/lens/"
const STATIC = /\/(vendor\/|icons\/)/;
const SHELL = ["./", "index.html", "style.css", "app.js", "livecore.js", "live-ui.js", "newslive.js", "alertrules.js", "explain.js",
  "payoff.js", "lens.js", "readguide.js", "plainwords.js", "manifest.webmanifest", "vendor/echarts.min.js", "icons/icon-192.png", "icons/icon.svg"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).catch(() => null).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k.startsWith("marketlens-") && k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function cacheable(req) {
  if (req.method !== "GET") return false;
  const u = new URL(req.url);
  if (u.origin !== self.location.origin || !u.pathname.startsWith(SCOPE)) return false;     // the relay is outside /lens/
  if (req.headers.has("authorization")) return false;                                      // never a keyed request
  return true;
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (!cacheable(req)) return;                                   // the browser handles it as if there were no worker
  const path = new URL(req.url).pathname;
  if (STATIC.test(path)) {
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(VERSION).then((c) => c.put(req, copy)); }
      return res;
    })));
    return;
  }
  e.respondWith(fetch(req).then((res) => {
    if (res.ok) { const copy = res.clone(); caches.open(VERSION).then((c) => c.put(req, copy)); }
    return res;
  }).catch(() => caches.match(req).then((hit) => hit || (req.mode === "navigate" ? caches.match("index.html") : Response.error()))));
});
