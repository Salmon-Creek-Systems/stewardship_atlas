// Headless check of a STAC Browser build (templates/stac_browser) on an atlas's
// published catalog, before publishing it. Serve the built site tree so that
// /local/stac/ resolves, then run this with Playwright from any node_modules:
//
//   python scripts/publish_site_assets.py --out-dir /tmp/site
//   mkdir -p /tmp/serve && ln -sfn /tmp/site /tmp/serve/local
//   (cd /tmp/serve && python3 -m http.server 8765 --bind 127.0.0.1) &
//   node scripts/stac_browser_probe.cjs <path/to/node_modules/playwright> <out dir> <chrome executable>
//
// Writes <out dir>/stac_grange.png and prints the page text and any JS errors.
// fireatlas.org requests are proxied through node so localhost's origin
// doesn't trip CORS (on fireatlas.org it's the same origin).
const { chromium } = require(process.argv[2]);
(async () => {
  const browser = await chromium.launch({ executablePath: process.argv[4] });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const errors = [];
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
  await page.route('https://fireatlas.org/**', async route => {
    const r = await fetch(route.request().url());
    const body = Buffer.from(await r.arrayBuffer());
    await route.fulfill({ status: r.status, body,
      headers: { 'content-type': r.headers.get('content-type') || 'application/json',
                 'access-control-allow-origin': '*' } });
  });
  await page.goto('http://127.0.0.1:8765/local/stac/#/external/fireatlas.org/grange/catalog/catalog.json');
  await page.waitForTimeout(8000);
  await page.screenshot({ path: process.argv[3] + '/stac_grange.png' });
  console.log('title:', await page.title());
  console.log((await page.innerText('body')).slice(0, 800));
  console.log('ERRORS', errors.slice(0, 10));
  await browser.close();
})();
