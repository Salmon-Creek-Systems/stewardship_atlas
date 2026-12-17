// Run: node --test infrastructure/cdk/functions/*.test.mjs
// templates/js/help_atlas.js: help pages' ATLASNAME addresses become live links.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const SOURCE = readFileSync(new URL('../../../templates/js/help_atlas.js', import.meta.url), 'utf8');
const { helpAtlasName, fillAtlas } = new Function(SOURCE + '\nreturn { helpAtlasName, fillAtlas };')();

test('the atlas comes from ?atlas=', () => {
    assert.equal(helpAtlasName('?atlas=south_fork_eel'), 'south_fork_eel');
    assert.equal(helpAtlasName(''), null);
    assert.equal(helpAtlasName('?atlas='), null);
});

test('anything but an ID is ignored, so a crafted link cannot change where addresses go', () => {
    for (const bad of ['..%2Fapi', 'a/b', 'a.b', '%3Cb%3E', 'a?x', 'a b']) {
        assert.equal(helpAtlasName('?atlas=' + bad), null, bad);
    }
});

test('an address becomes a link, other text only gets the ID', () => {
    assert.deepEqual(fillAtlas('https://fireatlas.org/ATLASNAME/staging/', 'sfm'),
                     { text: 'https://fireatlas.org/sfm/staging/', href: 'https://fireatlas.org/sfm/staging/' });
    assert.deepEqual(fillAtlas('ATLASNAME@fireatlas.org', 'sfm'),
                     { text: 'sfm@fireatlas.org', href: null });
    assert.equal(fillAtlas('roads', 'sfm'), null);
});
