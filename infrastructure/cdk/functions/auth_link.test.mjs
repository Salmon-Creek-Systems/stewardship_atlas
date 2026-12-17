// Run: node --test infrastructure/cdk/functions/*.test.mjs
// templates/js/auth_link.js: what the console's Log in / Log out link becomes.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const SOURCE = readFileSync(new URL('../../../templates/js/auth_link.js', import.meta.url), 'utf8');
const authLink = new Function(SOURCE + '\nreturn authLink;')();

test('logged in: log out', () => {
    assert.deepEqual(authLink(200, '/kennedy/staging/outlets/console/admin/'),
                     { text: 'Log out', href: '/api/auth/logout' });
});

test('not logged in: log in, coming back to this page', () => {
    assert.deepEqual(authLink(401, '/kennedy/current/outlets/console/public/?a=1'),
                     { text: 'Log in',
                       href: '/api/auth/login?next=%2Fkennedy%2Fcurrent%2Foutlets%2Fconsole%2Fpublic%2F%3Fa%3D1' });
});

test('no API here (the box, a file): no link', () => {
    for (const status of [0, 404, 500, 502]) {
        assert.equal(authLink(status, '/'), null);
    }
});

test("the /api/me check skips the page's fetch wrapper, so a logged-out visitor isn't sent to log in", async () => {
    let onReady;
    const calls = [];
    const link = { hidden: true };
    const window = {
        location: { pathname: '/kennedy/current/outlets/console/public/', search: '' },
        fetch: async (url) => { calls.push(url); return { status: 401 }; },
    };
    const document = {
        addEventListener: (_event, fn) => { onReady = fn; },
        querySelectorAll: () => [link],
    };
    new Function('window', 'document', 'fetch', SOURCE)(window, document, (...a) => window.fetch(...a));
    // console_new.html replaces window.fetch after this script loads.
    window.fetch = async () => { throw new Error('went through the wrapper'); };
    onReady();
    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(calls, ['/api/me']);
    assert.equal(link.textContent, 'Log in');
    assert.equal(link.hidden, false);
});
