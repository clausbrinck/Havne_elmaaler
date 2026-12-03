// Service worker til elmåler-appen. Gemmer kun faste filer (stil, script, ikoner) og en offline-side.
// Sider med medlemmets forbrug hentes altid fra serveren og gemmes ALDRIG på telefonen.
const CACHE = "elmaaler-{{ version }}";
const FASTE = [
  "{{ url_for('offline') }}",
  "{{ url_for('static', filename='style.css') }}",
  "{{ url_for('static', filename='app.js') }}",
  "{{ url_for('static', filename='logo.png') }}",
  "{{ url_for('static', filename='ikoner/ikon-192.png') }}",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(FASTE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((navne) => Promise.all(navne.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const r = e.request;
  if (r.method !== "GET") return;
  const url = new URL(r.url);
  if (url.origin !== location.origin) return;
  if (r.mode === "navigate") {
    // sider: altid fra nettet – uden forbindelse vises offline-siden
    e.respondWith(fetch(r).catch(() => caches.match("{{ url_for('offline') }}")));
    return;
  }
  if (url.pathname.startsWith("/static/")) {
    // faste filer: hurtigt fra telefonen, opdateres i baggrunden
    e.respondWith(caches.open(CACHE).then((c) => c.match(r).then((gemt) => {
      const net = fetch(r).then((svar) => { if (svar.ok) c.put(r, svar.clone()); return svar; }).catch(() => gemt);
      return gemt || net;
    })));
  }
});
