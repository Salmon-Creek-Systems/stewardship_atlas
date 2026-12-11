// Run: node --test infrastructure/cdk/functions/*.test.mjs
// templates/js/version_badge.js: which version a page says it is.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const SOURCE = readFileSync(new URL('../../../templates/js/version_badge.js', import.meta.url), 'utf8');
const { versionBadge, versionDate } = new Function(
    SOURCE + '\nreturn { versionBadge, versionDate };')();

const POINTER = { atlas: 'kennedy', version: '2026-12-01_21-36-48',
                  published_at: '2026-12-01T21:37:22.685794' };

test('staging: the working copy, no pointer needed', () => {
    const b = versionBadge('/kennedy/staging/outlets/overlook/', null);
    assert.equal(b.kind, 'staging');
    assert.equal(b.text, 'Working copy · not published');
    assert.equal(b.href, undefined);
});

test('current: named by current.json', () => {
    const b = versionBadge('/kennedy/current/outlets/console/public/', POINTER);
    assert.equal(b.kind, 'current');
    assert.equal(b.text, 'Current · Dec 1, 2026');
    assert.match(b.title, /2026-12-01_21-36-48/);
});

test('current without current.json: still says current', () => {
    assert.equal(versionBadge('/kennedy/current/outlets/overlook/', null).text, 'Current');
});

test('the live version by name counts as current', () => {
    const b = versionBadge('/kennedy/2026-12-01_21-36-48/outlets/overlook/', POINTER);
    assert.equal(b.kind, 'current');
});

test('an older version links to the same page under current/', () => {
    const b = versionBadge('/kennedy/2026-11-20_10-00-00/outlets/console/public/', POINTER);
    assert.equal(b.kind, 'older');
    assert.equal(b.text, 'Older version · Nov 20, 2026');
    assert.equal(b.href, '/kennedy/current/outlets/console/public/');
});

test('an older version is still named when current.json is unreadable', () => {
    assert.equal(versionBadge('/kennedy/2026-11-20_10-00-00/outlets/webmap/', null).kind, 'older');
});

test('anything else: no badge', () => {
    for (const p of ['/', '/local/documents/help/', '/kennedy/', '/kennedy/current/catalog.json',
                     '/kennedy/notaversion/outlets/webmap/', '/Users/me/atlas/outlets/console/index.html']) {
        assert.equal(versionBadge(p, POINTER), null, p);
    }
});

test('dates are read as text, so no time zone moves the day', () => {
    assert.equal(versionDate('2026-01-01T00:30:00'), 'Jan 1, 2026');
    assert.equal(versionDate('2026-12-31_23-59-59'), 'Dec 31, 2026');
    assert.equal(versionDate('nope'), null);
});
