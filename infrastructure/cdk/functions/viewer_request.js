// Viewer-request function for the static behaviors (public outlets and the
// private staging tier). /api/* has its own behavior and never sees this.
//
// Does what the box's nginx did for URLs, in this order:
//   1. {atlas}.DOMAIN/...       -> DOMAIN/{atlas}/...   (old per-atlas hosts)
//   2. /identify_as_scs         -> sets the fa_owner cookie (usage report)
//   3. /                        -> the landing page (local/index.html)
//      /create                  -> the create page (local/create/index.html)
//      /usage                   -> /api/usage/index.html (the usage report, scs-admin)
//      /superadmin              -> /api/superadmin (deployment-wide page, scs-admin)
//      /favicon.ico, /apple-touch-icon.png -> /local/... (browsers ask at the root)
//   4. /biochar_atlas_poc       -> the ABI demo's biochar page
//   5. /{atlas} or /{atlas}/    -> that atlas's published public console
//   6. /{atlas}/CURRENT/...     -> /{atlas}/current/...  (the box's symlink)
//   7. .../outlets/html/...     -> .../outlets/console/... (retired console)
//   8. a directory URL          -> its index.html (S3 behind OAC doesn't index);
//      without its trailing slash, a 301 to the slashed URL first
//   9. a published version's private file -> its stamped archive key in the
//      private bucket, for members only (see route() below)
//
// ATLAS_DOMAIN's placeholder is replaced at synth with the distribution's domain
// (empty on staging, which turns rule 1 off), PRIVATE_ORIGIN_ID's with the
// private bucket's origin id (empty turns rule 9 off). The stack drops comment
// lines at synth to stay under CloudFront's 10 KB limit, so comment freely.
// Tests: viewer_request.test.mjs.

import cf from 'cloudfront';
import crypto from 'crypto';

var ATLAS_DOMAIN = '__ATLAS_DOMAIN__';
var PRIVATE_ORIGIN_ID = '__PRIVATE_ORIGIN_ID__';

// Hosts under the domain that are not atlases.
var NON_ATLAS_HOSTS = { 'www': true, 'next': true };
// Old host names whose atlas has a different name.
var HOST_ALIASES = { 'westportvfd': 'westport' };

// First path segments that are not atlases (rule 5 must not catch them).
var RESERVED = {
    'local': true, 'api': true, 'usage': true, 'superadmin': true, 'templates': true,
    'create': true, 'create-preview': true, 'create-starters': true,
    'create-status': true, 'create_atlas': true,
    'identify_as_scs': true, 'biochar_atlas_poc': true,
    // The site STAC catalog listing every atlas (federation_sources, #224).
    'catalog': true
};

var TEN_YEARS = 315360000;

function queryString(querystring) {
    var parts = [];
    for (var key in querystring) {
        var entry = querystring[key];
        var values = entry.multiValue ? entry.multiValue : [entry];
        for (var i = 0; i < values.length; i++) {
            var value = values[i].value;
            parts.push(value === '' ? key : key + '=' + value);
        }
    }
    return parts.length ? '?' + parts.join('&') : '';
}

function redirect(status, location) {
    return {
        statusCode: status,
        statusDescription: status === 301 ? 'Moved Permanently' : 'Found',
        headers: { 'location': { value: location } }
    };
}

function identifyAsScs(host) {
    // Domain=.fireatlas.org covers every *.fireatlas.org site; a browser
    // refuses it on any other host (staging's cloudfront.net), so it is only
    // set when this is the atlas domain.
    var attributes = 'Path=/; Max-Age=' + TEN_YEARS + '; Secure; SameSite=Lax';
    if (ATLAS_DOMAIN && host.endsWith(ATLAS_DOMAIN)) {
        attributes = 'Domain=.' + ATLAS_DOMAIN + '; ' + attributes;
    }
    return {
        statusCode: 200,
        statusDescription: 'OK',
        headers: { 'content-type': { value: 'text/html; charset=utf-8' },
                   'cache-control': { value: 'no-store' } },
        cookies: { 'fa_owner': { value: '1', attributes: attributes } },
        body: {
            encoding: 'text',
            data: '<!doctype html><meta name="viewport" content="width=device-width">' +
                  '<p style="font:16px sans-serif;margin:2em">This browser is now marked ' +
                  'as SCS and left out of the usage report.</p>'
        }
    };
}

function rewrite(event) {
    var request = event.request;
    var uri = request.uri;
    var host = (request.headers.host && request.headers.host.value) || '';
    var query = queryString(request.querystring);

    // 1. Old per-atlas hosts.
    if (ATLAS_DOMAIN && host !== ATLAS_DOMAIN && host.endsWith('.' + ATLAS_DOMAIN)) {
        var sub = host.slice(0, host.length - ATLAS_DOMAIN.length - 1);
        if (sub.indexOf('.') === -1 && !NON_ATLAS_HOSTS[sub]) {
            var atlas = HOST_ALIASES[sub] || sub;
            return redirect(301, 'https://' + ATLAS_DOMAIN + '/' + atlas + uri + query);
        }
        if (sub === 'www') {
            return redirect(301, 'https://' + ATLAS_DOMAIN + uri + query);
        }
    }

    // 2.
    if (uri === '/identify_as_scs') {
        return identifyAsScs(host);
    }

    // 3.
    if (uri === '/' || uri === '/index.html') {
        request.uri = '/local/index.html';
        return request;
    }
    if (uri === '/create' || uri === '/create/') {
        request.uri = '/local/create/index.html';
        return request;
    }
    if (uri === '/favicon.ico' || uri === '/apple-touch-icon.png') {
        request.uri = '/local' + uri;
        return request;
    }
    if (uri === '/usage' || uri.indexOf('/usage/') === 0) {
        var page = (uri === '/usage' || uri === '/usage/') ? '/usage/index.html' : uri;
        return redirect(302, '/api' + page + query);
    }
    if (uri === '/superadmin' || uri === '/superadmin/') {
        return redirect(302, '/api/superadmin' + query);
    }

    // 4.
    if (uri === '/biochar_atlas_poc') {
        return redirect(302, '/abi_demo/staging/outlets/biochar_webedit/');
    }

    var segments = uri.split('/');   // ['', atlas, ...]

    // 5.
    var bareAtlas = /^\/[A-Za-z0-9_-]+\/?$/.test(uri);
    if (bareAtlas && !RESERVED[segments[1]]) {
        return redirect(302, '/' + segments[1] + '/current/outlets/console/public/');
    }

    // 6.
    if (segments.length > 2 && segments[2] === 'CURRENT' && !RESERVED[segments[1]]) {
        segments[2] = 'current';
        return redirect(301, segments.join('/') + query);
    }

    // 7. The same role and page of the console; a bare html/ goes to public.
    var html = uri.indexOf('/outlets/html');
    if (html !== -1) {
        var before = uri.slice(0, html);
        var rest = uri.slice(html + '/outlets/html'.length);
        if (rest === '' || rest === '/') {
            return redirect(301, before + '/outlets/console/public/');
        }
        if (rest.charAt(0) === '/') {
            return redirect(301, before + '/outlets/console' + rest + query);
        }
    }

    // 8. A directory URL without its slash is redirected to the slashed form,
    // as nginx did, rather than served in place: served at .../console/admin
    // the page's relative links resolve one level too high (.../outlets/webmap/
    // becomes .../staging/webmap/, an S3 "no such key").
    if (uri.endsWith('/')) {
        request.uri = uri + 'index.html';
    } else if (!segments[segments.length - 1].includes('.')) {
        return redirect(301, uri + '/' + query);
    }
    return request;
}


// --- 9. A published version's private part ----------------------------------
//
// documents/development/versions_and_access_design.md. A version's public files
// are served from the outlets bucket as before. Its private outlets and layers
// stay where publish archived them, at stamped keys in the private bucket, and
// the KeyValueStore says which they are (python/member_routes.py writes it):
//
//   {atlas}/{version}/outlets  {"private_webmap": stamp, "console/internal": stamp}
//   {atlas}/{version}/layers   {"private_notes": stamp}     ({version} may be current)
//   {atlas}/layers             {"private_notes": "internal"} (the stamped URLs STAC names)
//   _member_cookie_key         the HMAC key of the member cookie
//
// A listed path is rewritten to its archive key and sent to the private origin,
// if the member cookie (python/atlas_auth.py, member_cookie_value) is valid for
// the atlas; otherwise to a key the bucket won't serve, so the 403 brings up the
// login page as it does for staging. This runs before the cache, so a cached
// private file is still checked on every request.

var MEMBER_COOKIE = 'atlas_member';
var MEMBER_KEY = '_member_cookie_key';
// An object S3 refuses (it exists, CloudFront has no GetObject grant on it): its
// 403 shows the login page. scripts/sync_member_cookie_key.py creates it; a
// missing key would be a 404, because CloudFront may list the private bucket.
var REFUSED = '/_member_required';

async function kvsGet(key) {
    try {
        return await cf.kvs().get(key);
    } catch (e) {
        return null;    // no such key
    }
}

async function kvsJson(key) {
    var text = await kvsGet(key);
    if (!text) return null;
    try {
        return JSON.parse(text);
    } catch (e) {
        return null;
    }
}

function sameText(a, b) {
    if (a.length !== b.length) return false;
    var diff = 0;
    for (var i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
    return diff === 0;
}

function base64urlText(text) {
    var b64 = text.replace(/-/g, '+').replace(/_/g, '/');
    while (b64.length % 4) b64 += '=';
    return Buffer.from(b64, 'base64').toString('utf8');
}

// Mirrors atlas_auth.read_member_cookie and member_may_read.
async function memberMayRead(request, atlas, tier) {
    var cookie = request.cookies && request.cookies[MEMBER_COOKIE];
    if (!cookie || !cookie.value) return false;
    var parts = cookie.value.split('.');
    if (parts.length !== 2) return false;
    var key = await kvsGet(MEMBER_KEY);
    if (!key) return false;
    var expected = crypto.createHmac('sha256', key).update(parts[0]).digest('hex');
    if (!sameText(expected, parts[1])) return false;
    var payload;
    try {
        payload = JSON.parse(base64urlText(parts[0]));
    } catch (e) {
        return false;
    }
    if (!payload || !(payload.exp > Date.now() / 1000)) return false;
    if (payload.all) return true;
    var roles = (payload.atlases || {})[atlas] || [];
    return roles.indexOf(tier) !== -1;
}

// Where a private request goes in the archive, and at what tier; null when the
// path isn't private. segments: ['', atlas, version|'layers', kind, name, ...].
async function privateTarget(segments) {
    var atlas = segments[1];
    if (segments[2] === 'layers') {
        // /{atlas}/layers/{name}/{stamp}/{file}: a stamped URL, as STAC names it.
        if (segments.length < 6) return null;
        var tiers = await kvsJson(atlas + '/layers');
        var tier = tiers && tiers[segments[3]];
        return tier ? { uri: segments.join('/'), tier: tier } : null;
    }
    var kind = segments[3];
    if ((kind !== 'outlets' && kind !== 'layers') || segments.length < 6) return null;
    var entries = await kvsJson(atlas + '/' + segments[2] + '/' + kind);
    if (!entries) return null;
    var name = segments[4];
    // A role variant inside a public outlet first (console/internal), then the
    // whole outlet or layer.
    if (segments.length > 6 && entries[name + '/' + segments[5]]) {
        return { uri: ['', atlas, kind, name, entries[name + '/' + segments[5]]]
                     .concat(segments.slice(5)).join('/'), tier: 'internal' };
    }
    if (entries[name]) {
        return { uri: ['', atlas, kind, name, entries[name]].concat(segments.slice(5)).join('/'),
                 tier: 'internal' };
    }
    return null;
}

async function route(request) {
    if (!PRIVATE_ORIGIN_ID) return request;
    var segments = request.uri.split('/');
    if (segments.length < 5 || RESERVED[segments[1]] || segments[2] === 'staging') {
        return request;
    }
    var target = await privateTarget(segments);
    if (!target) return request;
    var allowed = await memberMayRead(request, segments[1], target.tier);
    request.uri = allowed ? target.uri : REFUSED;
    cf.selectRequestOriginById(PRIVATE_ORIGIN_ID);
    return request;
}

async function handler(event) {
    var result = rewrite(event);
    // A response (redirect, cookie page) goes back as is; a request may be routed.
    if (result.statusCode) return result;
    return route(result);
}
