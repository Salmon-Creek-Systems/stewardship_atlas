// Headless check of a published webmap that draws layers from vector tiles
// (in_outlets): source type per layer, features drawn, legend rows, and the
// KB downloaded per .pmtiles/.geojson file at the opening view.
//
//   node scripts/webmap_tiles_probe.cjs <path/to/node_modules/playwright-core> <out dir> <chrome> <atlas> [layer ...]
//
// Defaults to roads and creeks; writes <out dir>/<atlas>_webmap.png.
const { chromium } = require(process.argv[2]);
const atlas = process.argv[5];
const LAYERS = process.argv.slice(6).length ? process.argv.slice(6) : ['roads', 'creeks'];
(async () => {
  const browser = await chromium.launch({ executablePath: process.argv[4], args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const bytes = {}; const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('response', async r => {
    const u = new URL(r.url()).pathname;
    if (/\.(pmtiles|geojson)$/.test(u)) {
      try { const b = await r.body(); const k = u.split('/').pop(); bytes[k] = (bytes[k] || 0) + b.length; } catch (e) {}
    }
  });
  const t0 = Date.now();
  await page.goto(`https://fireatlas.org/${atlas}/current/outlets/webmap/`);
  await page.waitForFunction(() => typeof map !== 'undefined' && map.loaded() && map.areTilesLoaded(), null, { timeout: 60000 });
  const loadMs = Date.now() - t0;
  const info = await page.evaluate((layers) => ({
    zoom: map.getZoom().toFixed(1),
    sources: Object.fromEntries(layers.map(s => [s, map.getSource(s) && map.getSource(s).type])),
    rendered: Object.fromEntries(layers.filter(l => map.getLayer(l + '-layer'))
      .map(l => [l, map.queryRenderedFeatures({ layers: [l + '-layer'] }).length])),
    legend: [...document.querySelectorAll('.maplibregl-legend-list .legend-table tr')].map(r => r.innerText.trim()).filter(Boolean),
  }), LAYERS);
  await page.screenshot({ path: process.argv[3] + '/' + atlas + '_webmap.png' });
  console.log(JSON.stringify({ loadMs, ...info, kb: Object.fromEntries(Object.entries(bytes).map(([k, v]) => [k, Math.round(v / 1024)])) }, null, 1));
  console.log('PAGE ERRORS', errors);
  await browser.close();
})();
