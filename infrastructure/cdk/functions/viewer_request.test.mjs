// Run: node --test infrastructure/cdk/functions/*.test.mjs
// (node is at ~/.local/node/bin on the laptop.) Loads viewer_request.js the way
// the stack does, with the domain substituted, and checks the rewrite table.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const SOURCE = readFileSync(new URL('./viewer_request.js', import.meta.url), 'utf8');

function load(domain) {
    const src = SOURCE.replaceAll('__ATLAS_DOMAIN__', domain);
    return new Function(src + '\nreturn handler;')();
}

function event(uri, { host = 'fireatlas.org', query = {} } = {}) {
    const querystring = {};
    for (const [k, v] of Object.entries(query)) querystring[k] = { value: v };
    return { request: { uri, querystring, headers: { host: { value: host } } } };
}

const prod = load('fireatlas.org');
const staging = load('');

const location = (r) => r.headers.location.value;

test('outlet directories get index.html', () => {
    assert.equal(prod(event('/kennedy/current/outlets/webmap/')).uri,
                 '/kennedy/current/outlets/webmap/index.html');
    assert.equal(prod(event('/kennedy/current/layers/roads/roads.geojson')).uri,
                 '/kennedy/current/layers/roads/roads.geojson');
});

test('a directory URL without its slash redirects to the slashed form', () => {
    // Served in place, a page's relative links resolve one level too high:
    // console/admin's ../../webmap/ became {atlas}/staging/webmap/ (2026-12-09).
    let r = prod(event('/kennedy/current/outlets/webmap'));
    assert.equal(r.statusCode, 301);
    assert.equal(location(r), '/kennedy/current/outlets/webmap/');
    r = staging(event('/sfm/staging/outlets/console/admin'));
    assert.equal(r.statusCode, 301);
    assert.equal(location(r), '/sfm/staging/outlets/console/admin/');
});

test('the slash redirect keeps the query string', () => {
    const r = prod(event('/kennedy/current/outlets/webmap', { query: { s: 'abc', embed: '1' } }));
    assert.equal(location(r), '/kennedy/current/outlets/webmap/?s=abc&embed=1');
});

test('a file URL is not redirected', () => {
    const r = prod(event('/kennedy/current/outlets/runbook/runbook.pdf'));
    assert.equal(r.statusCode, undefined);
    assert.equal(r.uri, '/kennedy/current/outlets/runbook/runbook.pdf');
});

test('a version path is served as is', () => {
    assert.equal(prod(event('/kennedy/2026-11-25_10-00-00/outlets/webmap/')).uri,
                 '/kennedy/2026-11-25_10-00-00/outlets/webmap/index.html');
});

test('the box CURRENT symlink path redirects to current, keeping the query', () => {
    const r = prod(event('/kennedy/CURRENT/outlets/webmap/', { query: { s: 'abc' } }));
    assert.equal(r.statusCode, 301);
    assert.equal(location(r), '/kennedy/current/outlets/webmap/?s=abc');
});

test('a bare atlas goes to its published public console', () => {
    for (const uri of ['/kennedy', '/kennedy/']) {
        const r = prod(event(uri));
        assert.equal(r.statusCode, 302);
        assert.equal(location(r), '/kennedy/current/outlets/console/public/');
    }
});

test('reserved top-level paths are not atlases', () => {
    for (const uri of ['/local', '/create', '/templates/', '/catalog']) {   // /usage: its own test
        // A slashless /local gets rule 8's slash redirect; what matters is
        // that rule 5 never sends a reserved path to an atlas console.
        const r = prod(event(uri));
        assert.ok(!r.statusCode || !location(r).includes('/outlets/console/'),
                  `${uri} should not go to an atlas console`);
    }
});

test('the retired html console maps to the same role and page', () => {
    let r = prod(event('/scvfd/staging/outlets/html/'));
    assert.equal(location(r), '/scvfd/staging/outlets/console/public/');
    r = prod(event('/scvfd/staging/outlets/html'));
    assert.equal(location(r), '/scvfd/staging/outlets/console/public/');
    r = prod(event('/scvfd/current/outlets/html/admin/index.html', { query: { a: '1' } }));
    assert.equal(r.statusCode, 301);
    assert.equal(location(r), '/scvfd/current/outlets/console/admin/index.html?a=1');
});

test('an outlet merely starting with html is not the retired console', () => {
    assert.equal(prod(event('/scvfd/current/outlets/html_export/')).uri,
                 '/scvfd/current/outlets/html_export/index.html');
});

test('the landing page', () => {
    assert.equal(prod(event('/')).uri, '/local/index.html');
});

test('the root icons are served from /local/', () => {
    assert.equal(prod(event('/favicon.ico')).uri, '/local/favicon.ico');
    assert.equal(prod(event('/apple-touch-icon.png')).uri, '/local/apple-touch-icon.png');
    assert.equal(staging(event('/favicon.ico', { host: 'd1y2f6bmf8ds3m.cloudfront.net' })).uri,
                 '/local/favicon.ico');
});

test('the usage report is served by the API', () => {
    let r = prod(event('/usage'));
    assert.equal(r.statusCode, 302);
    assert.equal(location(r), '/api/usage/index.html');
    assert.equal(location(prod(event('/usage/'))), '/api/usage/index.html');
    assert.equal(location(prod(event('/usage/report.html'))), '/api/usage/report.html');
});

test('the superadmin page is served by the API', () => {
    for (const uri of ['/superadmin', '/superadmin/']) {
        let r = prod(event(uri));
        assert.equal(r.statusCode, 302);
        assert.equal(location(r), '/api/superadmin');
    }
});

test('the create page', () => {
    for (const uri of ['/create', '/create/']) {
        assert.equal(prod(event(uri)).uri, '/local/create/index.html');
    }
});

test('old per-atlas hosts redirect to the path form', () => {
    let r = prod(event('/staging/outlets/webmap/', { host: 'scvfd.fireatlas.org', query: { s: 'x' } }));
    assert.equal(r.statusCode, 301);
    assert.equal(location(r), 'https://fireatlas.org/scvfd/staging/outlets/webmap/?s=x');
    r = prod(event('/', { host: 'westportvfd.fireatlas.org' }));
    assert.equal(location(r), 'https://fireatlas.org/westport/');
    r = prod(event('/about', { host: 'www.fireatlas.org' }));
    assert.equal(location(r), 'https://fireatlas.org/about');
});

test('next.fireatlas.org and the apex are not atlas hosts', () => {
    assert.equal(prod(event('/', { host: 'next.fireatlas.org' })).uri, '/local/index.html');
    assert.equal(prod(event('/')).uri, '/local/index.html');
});

test('staging has no atlas domain, so no host redirects', () => {
    assert.equal(staging(event('/', { host: 'd1y2f6bmf8ds3m.cloudfront.net' })).uri,
                 '/local/index.html');
});

test('identify_as_scs sets the cookie for the whole domain on prod only', () => {
    let r = prod(event('/identify_as_scs'));
    assert.equal(r.statusCode, 200);
    assert.match(r.cookies.fa_owner.attributes, /^Domain=\.fireatlas\.org; Path=\//);
    r = staging(event('/identify_as_scs', { host: 'd1y2f6bmf8ds3m.cloudfront.net' }));
    assert.doesNotMatch(r.cookies.fa_owner.attributes, /Domain=/);
});

test('multi-valued and flag query parameters survive a redirect', () => {
    const e = event('/kennedy/CURRENT/x/');
    e.request.querystring = { a: { value: '1', multiValue: [{ value: '1' }, { value: '2' }] },
                              embed: { value: '' } };
    assert.equal(location(prod(e)), '/kennedy/current/x/?a=1&a=2&embed');
});
