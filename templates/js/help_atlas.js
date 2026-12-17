// Live links in help pages (/local/js/help_atlas.js, loaded by help.html).
// Help pages are shared by every atlas and write its ID as ATLASNAME. The
// console opens them with ?atlas=<id>; then each `https://fireatlas.org/ATLASNAME…`
// address becomes a link to that atlas, and any other code text gets the ID.
// Without ?atlas= the page is left as written.
var ATLAS_PLACEHOLDER = 'ATLASNAME';

// The atlas ID from a page's query string, or null if absent or not an ID.
function helpAtlasName(search) {
    var name = new URLSearchParams(search).get('atlas');
    return name && /^[A-Za-z0-9_-]+$/.test(name) ? name : null;
}

// What a code element's text becomes: {text, href} (href null when not an address).
function fillAtlas(text, atlas) {
    if (text.indexOf(ATLAS_PLACEHOLDER) === -1) return null;
    var filled = text.split(ATLAS_PLACEHOLDER).join(atlas);
    return { text: filled, href: filled.indexOf('https://fireatlas.org/') === 0 ? filled : null };
}

if (typeof document !== 'undefined') {
    document.addEventListener('DOMContentLoaded', function () {
        var atlas = helpAtlasName(window.location.search);
        if (!atlas) return;
        // Carry ?atlas= on to other help pages (the index's links, "see also"
        // links), since the console's sidebar opens the index with it.
        document.querySelectorAll('.help-page-content a[href]').forEach(function (a) {
            var href = a.getAttribute('href');
            if (/^[a-z]+:|^\/\/|^#/i.test(href) || !/\.html(#|$)/.test(href)) return;
            var hash = href.indexOf('#') === -1 ? '' : href.slice(href.indexOf('#'));
            var path = hash ? href.slice(0, href.indexOf('#')) : href;
            a.setAttribute('href', path + '?atlas=' + encodeURIComponent(atlas) + hash);
        });
        document.querySelectorAll('.help-page-content code').forEach(function (code) {
            // "Put your atlas's ID in place of ATLASNAME" has nothing left to say.
            if (code.textContent === ATLAS_PLACEHOLDER) {
                var note = code.closest('p');
                if (note) note.hidden = true;
                return;
            }
            var filled = fillAtlas(code.textContent, atlas);
            if (!filled) return;
            code.textContent = filled.text;
            if (!filled.href) return;
            var link = document.createElement('a');
            link.className = 'atlas-link';
            link.href = filled.href;
            link.target = '_blank';
            link.rel = 'noopener';
            code.replaceWith(link);
            link.appendChild(code);
        });
    });
}
