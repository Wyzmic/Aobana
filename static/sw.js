// Aobana's page for a tab that loads while Aobana is not running (app.js registers it, app.py
// serves it at /sw.js so it covers every page). The browser's own error page never loads again by
// itself: a phone's browser shows it for a tab it reopens after Termux was closed, and the next
// start then showed that error page instead of Aobana. This page asks every 0.2 s while it is on
// screen and loads the address again as soon as Aobana answers: a start waits 1.5 s for an open tab
// to answer before it opens another (launcher.py KEPT_TAB_WAIT), so asking once a second could miss
// it. Only a page load that fails is answered here; nothing is kept, so a new version of Aobana is
// never served from a cache. No navigation preload: when a preloaded load fails, Firefox for Android
// shows its own error page and never takes this worker's answer. A worker that turned preload on is
// replaced by this one, which turns it off.
const TEXT = {
  ja: ['Aobana は起動していません', 'Aobana を起動すると、このページを読み込みます。'],
  en: ['Aobana is not running', 'When you start Aobana, this page loads by itself.'],
};

// The page's own script: back here within a minute of reloading itself, Aobana answers and its page still
// fails to load, so each time it waits twice as long before the next reload, from 1 s up to 30 s (it
// reloaded as fast as it could, thousands of times); the first reload is at once. The third time back,
// it is this worker's own loads that fail, not Aobana (a browser that lets a page reach Aobana but not
// its worker): the worker is taken off and the page loads without it. The next page of Aobana
// registers it again. No comment inside the page: the published copy rewrites comment lines
function page() {
  return `<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>露草</title>
<style>
:root { color-scheme: light dark; }
body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
  font-family: system-ui, sans-serif; background: Canvas; color: CanvasText; }
.box { max-width: 30em; padding: 24px; text-align: center; }
h1 { font-size: 1.3em; margin: 0 0 .6em; }
p { margin: 0; opacity: .75; line-height: 1.6; }
</style></head><body><div class="box"><h1></h1><p></p></div>
<script>
const TEXT = ${JSON.stringify(TEXT)};
let lang = null;
try { lang = localStorage.getItem('lang'); } catch (e) {}
if (lang !== 'ja' && lang !== 'en') lang = /^ja\\b/i.test(navigator.language || '') ? 'ja' : 'en';
document.documentElement.lang = lang;
document.title = TEXT[lang][0];
document.querySelector('h1').textContent = TEXT[lang][0];
document.querySelector('p').textContent = TEXT[lang][1];
let timer = 0, asking = false;
let tries = 0, last = 0;
const readState = () => {
  try { const v = sessionStorage.getItem('aobana-offline'); if (v) return JSON.parse(v); } catch (e) {}
  try { return window.name.startsWith('aobana-offline:') ? JSON.parse(window.name.slice(15)) : null; } catch (e) { return null; }
};
const writeState = v => {
  const raw = JSON.stringify(v);
  try { sessionStorage.setItem('aobana-offline', raw); return; } catch (e) {}
  try { window.name = 'aobana-offline:' + raw; } catch (e) {}
};
const prev = readState();
if (Array.isArray(prev)) [tries, last] = prev;
if (!(Date.now() - last < 60000)) tries = 0;
const notBefore = Date.now() + (tries ? Math.min(30000, 1000 * 2 ** (tries - 1)) : 0);
function ask() {
  if (asking || document.visibilityState !== 'visible') return;
  clearTimeout(timer);
  asking = true;
  fetch('/api/alive?shown=1', { cache: 'no-store' }).then(r => r.ok, () => false).then(ok => {
    asking = false;
    const wait = notBefore - Date.now();
    if (!ok) timer = setTimeout(ask, 200);
    else if (wait > 0) timer = setTimeout(ask, wait);
    else {
      writeState([tries + 1, Date.now()]);
      const off = tries >= 2 && navigator.serviceWorker
        ? navigator.serviceWorker.getRegistration().then(r => r && r.unregister()).catch(() => {})
        : Promise.resolve();
      off.then(() => location.reload());
    }
  });
}
document.addEventListener('visibilitychange', ask);
window.addEventListener('pageshow', ask);
ask();
</script></body></html>`;
}

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', e => e.waitUntil((async () => {
  if (self.registration.navigationPreload) await self.registration.navigationPreload.disable();
  await self.clients.claim();
})()));

self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate') return;
  e.respondWith((async () => {
    try {
      return await fetch(e.request);
    } catch (err) {
      return new Response(page(), { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
    }
  })());
});
