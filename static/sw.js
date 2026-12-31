// 只快取頁面外殼，讓連不到電腦時仍能打開並顯示原因；對話、上傳檔與所有 /api 都不快取
const CACHE = 'cg-shell-1';
const SHELL = ['/', '/manifest.webmanifest', '/icon-180.png', '/icon-192.png'];
self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(caches.keys()
  .then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || !SHELL.includes(u.pathname)) return;
  e.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {   // 一律先向電腦要最新的，逾時或失敗才用快取
      const res = await fetch(e.request, {signal: AbortSignal.timeout ? AbortSignal.timeout(5000) : undefined});
      if (res.ok) await cache.put(u.pathname, res.clone());
      return res;
    } catch (err) { return (await cache.match(u.pathname)) || Response.error(); }
  })());
});
