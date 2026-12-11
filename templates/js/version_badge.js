// Which version of the atlas this page is (2026-12-10). Published once for the
// whole site at /local/js/version_badge.js (site_assets.py); a page with a
// <header class="topbar"> loads it, and the badge goes just left of the
// Log in / Log out link (auth_link.js), or at the bar's right end without one.
//
// The answer comes from the URL, so nothing is baked in at materialize time and
// a change here reaches every page that loads the script on the next site-asset
// publish:
//     /{atlas}/staging/outlets/…     the working copy, not published
//     /{atlas}/current/outlets/…     the published version, named by
//                                    /{atlas}/current.json (public)
//     /{atlas}/{version}/outlets/…   an older version, linking to current/
// Anything else (a page opened from disk, an unknown URL) shows no badge.

var VERSION_PATH_RE = /^\/([^\/]+)\/([^\/]+)\/outlets\//;
var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
              'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

// The date at the start of a version name ("2026-12-01_21-36-48") or an ISO
// timestamp, as "Dec 1, 2026". Read as text, so no time zone moves the day.
function versionDate(text) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(text || '');
    if (!m) return null;
    return MONTHS[Number(m[2]) - 1] + ' ' + Number(m[3]) + ', ' + m[1];
}

// Where the page sits: { atlas, segment } or null.
function versionPath(pathname) {
    var m = VERSION_PATH_RE.exec(pathname || '');
    return m ? { atlas: m[1], segment: m[2] } : null;
}

// The badge for a page, given its path and the atlas's current.json (or null
// when that couldn't be read). Returns { text, title, kind, href } or null.
function versionBadge(pathname, pointer) {
    var where = versionPath(pathname);
    if (!where) return null;
    var seg = where.segment;
    if (seg === 'staging') {
        return { text: 'Working copy · not published', kind: 'staging',
                 title: 'You are looking at unpublished work in progress.' };
    }
    var live = pointer && pointer.version;
    if (seg === 'current' || (live && seg === live)) {
        var when = pointer && versionDate(pointer.published_at || pointer.version);
        return { text: when ? 'Current · ' + when : 'Current', kind: 'current',
                 title: live ? 'Published version ' + live : 'The published version' };
    }
    var date = versionDate(seg);
    if (!date) return null;
    return { text: 'Older version · ' + date, kind: 'older',
             title: 'Version ' + seg + '. Click for the current version of this page.',
             href: pathname.replace('/' + where.atlas + '/' + seg + '/',
                                    '/' + where.atlas + '/current/') };
}

function placeVersionBadge(badge) {
    var bar = document.querySelector('header.topbar');
    if (!bar) return;
    var el = document.createElement(badge.href ? 'a' : 'span');
    el.className = 'topbar-version topbar-version-' + badge.kind;
    el.textContent = badge.text;
    el.title = badge.title;
    if (badge.href) el.href = badge.href + window.location.search + window.location.hash;
    var auth = bar.querySelector('[data-auth-link]');
    if (auth) auth.parentNode.insertBefore(el, auth);
    else bar.appendChild(el);
}

if (typeof document !== 'undefined') {
    document.addEventListener('DOMContentLoaded', function () {
        var where = versionPath(window.location.pathname);
        if (!where) return;
        var show = function (pointer) {
            var badge = versionBadge(window.location.pathname, pointer);
            if (badge) placeVersionBadge(badge);
        };
        if (where.segment === 'staging') { show(null); return; }
        fetch('/' + where.atlas + '/current.json', { cache: 'no-store' })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(show, function () { show(null); });
    });
}
