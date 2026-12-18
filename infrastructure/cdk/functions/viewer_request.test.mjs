// Run: node --test infrastructure/cdk/functions/*.test.mjs
// (node is at ~/.local/node/bin on the laptop.) Loads viewer_request.js the way
// the stack does, with the domain substituted, and checks the rewrite table.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import crypto from 'node:crypto';

const SOURCE = readFileSync(new URL('./viewer_request.js', import.meta.url), 'utf8');

function fakeCf(store) {
    const cf = {
        selected: null,
        kvs: () => ({
            get: async (key) => {
                if (!(key in store)) throw new Error('KeyNotFound');
                return store[key];
            },
        }),
        selectRequestOriginById: (id) => { cf.selected = id; },
    };
    return cf;
}

// The function's ES imports ('cloudfront', 'crypto') become parameters: a fake
// cf (KeyValueStore + origin selection) and node's crypto.
function compile(domain, originId) {
    const src = SOURCE.replaceAll('__ATLAS_DOMAIN__', domain)
        .replaceAll('__PRIVATE_ORIGIN_ID__', originId)
        .replace(/^import .*$/gm, '');
    return new Function('cf', 'crypto', src + '\nreturn { rewrite, handler };');
}

// The URL rules (1-8), synchronous.
function load(domain) {
    return compile(domain, '')(fakeCf({}), crypto).rewrite;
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


// --- 9. A published version's private part ----------------------------------

const KEY = 'test-member-key';
// From python: atlas_auth.member_cookie_value(groups, 4102444800, KEY).
const SCVFD_MEMBER = 'eyJhbGwiOmZhbHNlLCJhdGxhc2VzIjp7InNjdmZkIjpbImludGVybmFsIl0sIndlc3Rwb3J0IjpbImFkbWluIiwiaW50ZXJuYWwiXX0sImV4cCI6NDEwMjQ0NDgwMH0.0a1de48c7736462150f5c8b21359a313815822dc8851a0222d0cc8124689921a';
const SCS_ADMIN = 'eyJhbGwiOnRydWUsImF0bGFzZXMiOnt9LCJleHAiOjQxMDI0NDQ4MDB9.b119d2ad3c305d85cb94adee9c11c57c65fa41dbdba7703f9fda342a46999630';
const EXPIRED = 'eyJhbGwiOmZhbHNlLCJhdGxhc2VzIjp7InNjdmZkIjpbImludGVybmFsIl19LCJleHAiOjEwMDB9.0d577564a2e2ee671c74a8f474068de51e7db6cf62c59b27c7d298fbb38ffa70';

const V = '2026-12-18_10-00-00';
const STORE = {
    _member_cookie_key: KEY,
    [`scvfd/${V}/outlets`]: JSON.stringify({ private_webmap: '2026-12-01_09-00-00',
                                             'console/internal': V }),
    [`scvfd/${V}/layers`]: JSON.stringify({ private_notes: '2026-11-20_08-00-00' }),
    'scvfd/current/outlets': JSON.stringify({ private_webmap: '2026-12-01_09-00-00' }),
    'scvfd/layers': JSON.stringify({ private_notes: 'internal' }),
};

function routed(uri, { cookie, store = STORE, originId = 'private' } = {}) {
    const cf = fakeCf(store);
    const { handler } = compile('fireatlas.org', originId)(cf, crypto);
    const e = event(uri);
    e.request.cookies = cookie ? { atlas_member: { value: cookie } } : {};
    return handler(e).then((r) => ({ r, origin: cf.selected }));
}

test('a public file of a version is untouched', async () => {
    const { r, origin } = await routed(`/scvfd/${V}/outlets/webmap/`, { cookie: SCVFD_MEMBER });
    assert.equal(r.uri, `/scvfd/${V}/outlets/webmap/index.html`);
    assert.equal(origin, null);
});

test('a private outlet goes to its archive key for a member', async () => {
    const { r, origin } = await routed(`/scvfd/${V}/outlets/private_webmap/`, { cookie: SCVFD_MEMBER });
    assert.equal(r.uri, '/scvfd/outlets/private_webmap/2026-12-01_09-00-00/index.html');
    assert.equal(origin, 'private');
});

test('current is routed like a version', async () => {
    const { r } = await routed('/scvfd/current/outlets/private_webmap/js/webmap.js', { cookie: SCVFD_MEMBER });
    assert.equal(r.uri, '/scvfd/outlets/private_webmap/2026-12-01_09-00-00/js/webmap.js');
});

test('the members console inside the public console outlet is routed', async () => {
    const { r } = await routed(`/scvfd/${V}/outlets/console/internal/`, { cookie: SCVFD_MEMBER });
    assert.equal(r.uri, `/scvfd/outlets/console/${V}/internal/index.html`);
    // The public variant beside it is not.
    const pub = await routed(`/scvfd/${V}/outlets/console/public/`, { cookie: SCVFD_MEMBER });
    assert.equal(pub.r.uri, `/scvfd/${V}/outlets/console/public/index.html`);
    assert.equal(pub.origin, null);
});

test('a private layer of a version goes to its archive key', async () => {
    const { r } = await routed(`/scvfd/${V}/layers/private_notes/private_notes.geojson`, { cookie: SCVFD_MEMBER });
    assert.equal(r.uri, '/scvfd/layers/private_notes/2026-11-20_08-00-00/private_notes.geojson');
});

test('a stamped private layer URL (as STAC names it) is served in place', async () => {
    const uri = '/scvfd/layers/private_notes/2026-11-20_08-00-00/private_notes.geojson';
    const { r, origin } = await routed(uri, { cookie: SCVFD_MEMBER });
    assert.equal(r.uri, uri);
    assert.equal(origin, 'private');
    // A public layer's stamped URL stays on the public bucket.
    const pub = await routed('/scvfd/layers/roads/2026-11-20_08-00-00/roads.geojson', { cookie: SCVFD_MEMBER });
    assert.equal(pub.origin, null);
});

test('no cookie, an expired one, a forged one or another atlas: refused', async () => {
    const uri = `/scvfd/${V}/outlets/private_webmap/`;
    const forged = SCVFD_MEMBER.slice(0, -1) + (SCVFD_MEMBER.endsWith('a') ? 'b' : 'a');
    for (const cookie of [undefined, EXPIRED, forged, 'garbage']) {
        const { r, origin } = await routed(uri, { cookie });
        assert.equal(r.uri, '/_member_required', String(cookie));
        assert.equal(origin, 'private');   // its 403 brings up the login page
    }
    // SCVFD_MEMBER names scvfd and westport; kennedy is refused.
    const other = { ...STORE, [`kennedy/${V}/outlets`]: JSON.stringify({ private_webmap: V }) };
    const { r } = await routed(`/kennedy/${V}/outlets/private_webmap/`, { cookie: SCVFD_MEMBER, store: other });
    assert.equal(r.uri, '/_member_required');
});

test('scs-admin reads every atlas', async () => {
    const { r } = await routed(`/scvfd/${V}/outlets/private_webmap/`, { cookie: SCS_ADMIN });
    assert.equal(r.uri, '/scvfd/outlets/private_webmap/2026-12-01_09-00-00/index.html');
});

test('no member key in the store refuses even a valid cookie', async () => {
    const { _member_cookie_key, ...store } = STORE;
    const { r } = await routed(`/scvfd/${V}/outlets/private_webmap/`, { cookie: SCVFD_MEMBER, store });
    assert.equal(r.uri, '/_member_required');
});

test('staging and reserved paths are never routed', async () => {
    const store = { ...STORE, 'scvfd/staging/outlets': JSON.stringify({ private_webmap: V }) };
    const { r, origin } = await routed('/scvfd/staging/outlets/private_webmap/', { store });
    assert.equal(r.uri, '/scvfd/staging/outlets/private_webmap/index.html');
    assert.equal(origin, null);
    const local = await routed('/local/js/shared_utils.js');
    assert.equal(local.origin, null);
});

test('with no private origin configured, nothing is routed', async () => {
    const { r, origin } = await routed(`/scvfd/${V}/outlets/private_webmap/`, { originId: '' });
    assert.equal(r.uri, `/scvfd/${V}/outlets/private_webmap/index.html`);
    assert.equal(origin, null);
});

test('responses from the URL rules pass through the handler unchanged', async () => {
    const { r } = await routed('/scvfd');
    assert.equal(r.statusCode, 302);
});
