// Headless check of the /create page (templates/create_atlas.html) against
// create_preview's published style (the vector_tiles + map_style_json outlets).
// Serves the page and /local css/js from the repo checkout, stubs /api (an
// scs-admin /api/me), and proxies everything else to https://fireatlas.org,
// so it tests the working tree's page before publish_site_assets.py.
//
//   node scripts/create_page_probe.cjs <path/to/node_modules/playwright-core> <repo> <out dir> <chrome> [lng lat zoom]
//
// Prints the style's layers, features drawn per preview layer, legend rows,
// whether Go to moved into the Visibility panel, and the bbox of an area
// drawn with TerraDraw; writes <out dir>/create_z<zoom>.png. Chrome: e.g.
// ~/Library/Caches/ms-playwright/chromium-*/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing
const path = require('path');
const fs = require('fs');
const { chromium } = require(process.argv[2]);
const repo = process.argv[3], out = process.argv[4], chrome = process.argv[5];
const [lng, lat, zoom] = (process.argv.slice(6).length ? process.argv.slice(6) : ['-123.80', '40.80', '14']).map(Number);
const SITE = 'http://probe.test';
const types = { '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css' };
(async () => {
  const browser = await chromium.launch({ executablePath: chrome,
    args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const errors = [], tiles = [];
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (['error', 'warning'].includes(m.type())) errors.push(m.type() + ': ' + m.text()); });
  await page.route(SITE + '/**', async route => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    const local = (f) => route.fulfill({ status: 200, body: fs.readFileSync(f),
      headers: { 'content-type': types[path.extname(f)] || 'application/octet-stream' } });
    if (p === '/create') return local(path.join(repo, 'templates/create_atlas.html'));
    if (p.startsWith('/local/css/') || p.startsWith('/local/js/'))
      return local(path.join(repo, 'templates', p.slice('/local/'.length)));
    if (p === '/api/me') return route.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ username: 'probe', email: 'probe@example.org', all_atlases: true }) });
    if (p.startsWith('/api/')) return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
    const headers = {};
    const range = route.request().headers()['range'];
    if (range) headers['range'] = range;
    if (p.endsWith('.pmtiles')) tiles.push(p + (range ? ' ' + range : ''));
    const r = await fetch('https://fireatlas.org' + p + url.search, { headers });
    return route.fulfill({ status: r.status, body: Buffer.from(await r.arrayBuffer()),
      headers: { 'content-type': r.headers.get('content-type') || 'application/octet-stream',
                 ...(r.headers.get('content-range') ? { 'content-range': r.headers.get('content-range') } : {}) } });
  });
  await page.goto(SITE + '/create');
  await page.waitForTimeout(6000);
  const state = await page.evaluate(([lng, lat, zoom]) => {
    map.jumpTo({ center: [lng, lat], zoom });
    return true;
  }, [lng, lat, zoom]);
  await page.waitForTimeout(8000);
  let info = await page.evaluate(() => ({
    layers: map.getStyle().layers.map(l => l.id),
    rendered: Object.fromEntries(['parcels-layer', 'roads-layer', 'creeks-layer', 'buildings-layer']
      .filter(id => map.getLayer(id))
      .map(id => [id, map.queryRenderedFeatures({ layers: [id] }).length])),
    legendRows: [...document.querySelectorAll('.maplibregl-legend-list input[type=checkbox]')].length,
    viewPanelInLegend: !!document.querySelector('.maplibregl-legend-list #view-panel'),
    zoom: map.getZoom(),
  }));
  // Draw an area: Draw Area, four corners, then the first again to close.
  info.btn = await page.evaluate(() => { const b = document.getElementById('draw-btn'); return {disabled: b.disabled, visible: !!b.offsetParent}; });
  await page.click('#draw-btn');
  const pts = [[300, 300], [600, 300], [600, 550], [300, 550], [300, 300]];
  for (const [x, y] of pts) {
    await page.mouse.move(x, y, { steps: 8 }); await page.waitForTimeout(150);
    await page.mouse.down(); await page.mouse.up(); await page.waitForTimeout(400);
  }
  info.snapshot = await page.evaluate(() => td.getSnapshot().map(f => [f.geometry.type, f.properties.mode]));
  info.mode = await page.evaluate(() => td.getMode());
  await page.waitForTimeout(1000);
  info.drawnBbox = await page.evaluate(() => typeof drawnBbox !== 'undefined' ? drawnBbox : 'n/a');
  await page.screenshot({ path: path.join(out, `create_z${zoom}.png`) });
  console.log(JSON.stringify(info, null, 1));
  console.log('PMTILES REQUESTS', tiles.length, tiles.slice(0, 4));
  console.log('ERRORS', errors.slice(0, 12));
  await browser.close();
})();
