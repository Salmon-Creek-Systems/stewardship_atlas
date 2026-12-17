// Screenshots for documents/help/getting_started.md, with labeled callouts.
// Re-run after changing the console, webmap or webedit pages.
//
//   npm i playwright-core           (anywhere; point NODE_PATH at its node_modules)
//   aws s3 sync s3://scs-atlas-private-prod/ATLAS/staging/outlets WWW/ATLAS/staging/outlets
//   aws s3 sync s3://scs-atlas-private-prod/ATLAS/staging/layers  WWW/ATLAS/staging/layers
//   scripts/publish_site_assets.py --out-dir WWW/local
//   node scripts/help_screenshots.cjs WWW ATLAS documents/images/help
//
// Every fireatlas.org request is answered from WWW, so no login is needed and nothing
// can be changed on the real atlas.
const fs = require('fs'), path = require('path');
const { chromium } = require('playwright-core');
const [www, atlas, out] = process.argv.slice(2);
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
                '.geojson': 'application/json', '.png': 'image/png' };

// Pages are requested at their real address and answered from WWW, so links shown on
// screen (the Share box) are the real ones. `current` is served from the staging copy.
async function serve(route) {
    const url = new URL(route.request().url());
    let name = decodeURIComponent(url.pathname);
    if (name === '/api/me') {                       // logged in on staging pages only
        const admin = (route.request().headers().referer || '').includes('/staging/');
        return route.fulfill({ status: admin ? 200 : 401, contentType: 'application/json', body: '{}' });
    }
    if (name.startsWith('/api/')) return route.fulfill({ contentType: 'application/json', body: '{}' });
    name = name.replace(`/${atlas}/current/`, `/${atlas}/staging/`);
    const file = path.join(www, name.endsWith('/') ? name + 'index.html' : name);
    if (!fs.existsSync(file)) return route.fulfill({ status: 404, body: '' });
    return route.fulfill({ contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file) });
}

// Outline elements and label them. Each callout: [selector, element handle or {x,y,width,height}, label, side].
async function callouts(page, items) {
    for (const [target, label, side] of items) {
        const el = typeof target === 'string' ? await page.waitForSelector(target, { state: 'visible' }) : target;
        const box = el.boundingBox ? await el.boundingBox() : el;
        await page.evaluate(({ box, label, side }) => {
            const C = '#d4380d', P = 4;
            const frame = document.createElement('div');
            frame.style.cssText = `position:fixed;z-index:99998;pointer-events:none;box-sizing:border-box;border:3px solid ${C};` +
                `border-radius:6px;left:${box.x - P}px;top:${box.y - P}px;width:${box.width + 2 * P}px;height:${box.height + 2 * P}px`;
            const tag = document.createElement('div');
            tag.textContent = label;
            tag.style.cssText = `position:fixed;z-index:99999;pointer-events:none;background:${C};color:#fff;white-space:nowrap;` +
                'font:600 17px/1.2 -apple-system,Helvetica,Arial,sans-serif;padding:6px 10px;border-radius:6px';
            document.body.append(frame, tag);
            const t = tag.getBoundingClientRect(), G = P + 8;
            const at = {
                right: [box.x + box.width + G, box.y + box.height / 2 - t.height / 2],
                left: [box.x - G - t.width, box.y + box.height / 2 - t.height / 2],
                above: [box.x, box.y - G - t.height],
                below: [box.x, box.y + box.height + G],
            }[side];
            tag.style.left = Math.min(at[0], innerWidth - t.width - 8) + 'px';
            tag.style.top = at[1] + 'px';
        }, { box, label, side });
    }
}

(async () => {
    const browser = await chromium.launch({ executablePath: CHROME, args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
    const open = async (url, width = 1100, height = 640) => {
        const page = await browser.newPage({ viewport: { width, height } });
        page.setDefaultTimeout(60000);
        await page.route('https://fireatlas.org/**', serve);
        await page.goto(`https://fireatlas.org/${atlas}/` + url, { waitUntil: 'load' });
        await page.waitForTimeout(1500);
        return page;
    };
    const save = async (page, name) => {
        await page.screenshot({ path: path.join(out, name + '.jpg'), type: 'jpeg', quality: 82 });
        await page.close();
        console.log(name);
    };
    const mapReady = page => page.waitForFunction('window.atlasMapReady === true').then(() => page.waitForTimeout(2500));
    const layerRow = (page, name) => page.waitForSelector(`#layers-list li:has-text("${name}")`);

    let page = await open('current/outlets/console/public/');
    await page.waitForTimeout(9000);                 // the embedded map finishes loading
    await callouts(page, [['#sb-maps-section', 'Open the maps full size', 'right'], ['#sb-help-section', 'How-to pages', 'right'],
                          ['.topbar-auth', 'Log in', 'left']]);
    await save(page, 'start_console');

    page = await open('current/outlets/webmap/');
    await mapReady(page);
    await callouts(page, [['.maplibregl-ctrl-bottom-left .maplibregl-legend-list, .maplibregl-ctrl-bottom-left .maplibregl-ctrl-group',
                           'Visibility: background and layers', 'right'],
                          ['#share-view-btn', 'Share this view', 'left'], ['#three-d-link', '3D view', 'above']]);
    await save(page, 'start_webmap');

    page = await open('current/outlets/webmap/');
    await mapReady(page);
    await page.click('#share-view-btn');
    await page.waitForTimeout(500);
    await callouts(page, [['#share-copy-btn', 'Copy the link, then paste it anywhere', 'below']]);
    await save(page, 'start_share');

    page = await open('staging/outlets/console/admin/', 1100, 820);
    await callouts(page, [['#sb-maps-section', 'Open or rebuild the maps', 'right'], ['.panel-add', 'Add a layer', 'left'],
                          ['#sb-publish-btn', 'Make staging public', 'right'],
                          ['#sb-people-section', 'Who can log in', 'right']]);
    await save(page, 'start_admin');

    page = await open('staging/outlets/console/admin/', 1100, 640);
    const row = await layerRow(page, 'landmarks');
    await (await row.$('.dd-trigger:has-text("Alter")')).click();
    await page.waitForTimeout(300);
    await callouts(page, [[await row.$('.dd-menu.open .dd-item:has-text("Draw")'), 'Alter → Draw', 'left']]);
    await save(page, 'start_alter');

    page = await open('staging/outlets/webedit/landmarks_create.html', 1100, 720);
    await page.waitForTimeout(6000);
    await page.fill('#name', 'Trailhead parking');
    await page.mouse.click(430, 330);
    await page.waitForTimeout(800);
    await callouts(page, [[{ x: 418, y: 318, width: 24, height: 24 }, '1. Click the spot', 'below'],
                          ['#name', '2. Name it', 'left'], ['#save-button', '3. Save', 'below']]);
    await save(page, 'start_draw');

    await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
