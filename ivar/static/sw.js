/* IVAR GAMING service worker: caches the app shell only. API calls are never cached or queued,
   so offline mode shows the interface but does NOT process transactions. */
const VER = 'ivar-shell-v85';
const SHELL = ['/', '/style.css', '/ui.js', '/pages1.js', '/pages2.js', '/pages3.js', '/pages4.js', '/pages5.js', '/pages6.js', '/pages7.js', '/pages8.js', '/main.js', '/manifest.webmanifest', '/art/logo.svg', '/art/gamepad.svg', '/art/hero.svg',
  '/icons/icon-192.png', '/icons/icon-512.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(VER).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== VER).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || u.pathname.includes('/api/') || u.pathname.includes('/go/')) return;      // email links go straight to the server
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const c = r.clone(); caches.open(VER).then(ca => ca.put(e.request, c)); }
    return r;
  }).catch(() => caches.match(e.request).then(r => r || caches.match('/'))));
});
