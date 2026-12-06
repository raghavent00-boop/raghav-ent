// Phase 7: keeps the website and the data last seen on this device, so the app opens and reads with no internet.
// Saves made offline are not handled here: the page keeps them in its outbox (src/outbox.ts).
const SHELL = 'shell'
const DATA = 'api' // cleared on log out

self.addEventListener('install', (e) => e.waitUntil((async () => {
  const cache = await caches.open(SHELL)
  const html = await (await fetch('/', { cache: 'no-store' })).text()
  const files = [...html.matchAll(/(?:src|href)="(\/[^"]+)"/g)].map((m) => m[1]) // the built scripts, styles, icons
  await cache.addAll(['/', ...new Set(files)])
  await self.skipWaiting()
})()))

self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))

self.addEventListener('fetch', (e) => {
  const req = e.request
  const url = new URL(req.url)
  if (req.method !== 'GET' || url.origin !== location.origin) return
  if (url.pathname.startsWith('/api/')) e.respondWith(fresh(req, DATA, req))
  else if (req.mode === 'navigate') e.respondWith(fresh(req, SHELL, '/')) // every page of the app is index.html
  else e.respondWith(caches.match(req).then((hit) => hit || fresh(req, SHELL, req)))
})

/** The network first; with no network, the copy kept from last time. */
async function fresh(req, cacheName, key) {
  try {
    const res = await fetch(req)
    const json = (res.headers.get('content-type') || '').includes('json')
    if (res.ok && (cacheName === SHELL || json)) await (await caches.open(cacheName)).put(key, res.clone())
    return res
  } catch {
    // shortcut: old built files stay in the cache after an update; clear the site data if it ever grows large
    return (await caches.match(key)) || new Response(
      JSON.stringify({ detail: 'You are offline, and this was not opened on this device before.' }),
      { status: 503, headers: { 'Content-Type': 'application/json', 'X-Offline': '1' } })
  }
}
