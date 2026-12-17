#!/usr/bin/env python3
"""Check a published atlas actually serves, from the outside.

    ATLAS_CDN_URL=https://d1y2f6bmf8ds3m.cloudfront.net \
        python3 scripts/verify_published.py kennedy

Every bug in the Phase 3 read-path work was found by running against a real
bucket, and none by unit tests. The fixtures were always simpler than
production in the dimension that mattered — one version, relative URLs where
a wrong directory and a right one are the same empty string, one code path
filtered but not its twin. This checks the things a fixture cannot:

1. every published outlet's entry point returns 200;
2. no protected role variant (admin/internal/technical) is readable;
3. **every layer URL the published webmap actually emits resolves** — the
   join, not the two halves separately. A URL can be individually plausible
   at both ends and still point at nothing, which is exactly what shipped
   three times;
4. no layer the config declares protected is readable under the public prefix.

Exits non-zero if any check fails.
"""

import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'python'))
import config_checks  # noqa: E402

RED, GREEN, YELLOW, BOLD, OFF = '\033[31m', '\033[32m', '\033[33m', '\033[1m', '\033[0m'


# Publish creates a CloudFront invalidation but does not wait for it, and this
# runs immediately afterwards. A path that legitimately 403'd on a previous
# publish can still be serving that cached 403 for a short while — which would
# report a real fix as a failure. So a *failing* check is retried; a passing one
# is never retried, so this can only turn a false negative into a pass, never
# hide a real break.
RETRY_DELAYS = (5, 15, 30)


def status(url, timeout=30, retries=0):
    """HTTP status for a URL, or 0 if it could not be reached.

    With `retries`, a non-200 is re-checked after a delay, for edge caches that
    have not caught up with the invalidation this publish just issued.
    """
    def once():
        try:
            with urlopen(Request(url, method='GET'), timeout=timeout) as response:
                return response.status
        except HTTPError as exc:
            return exc.code
        except (URLError, OSError):
            return 0

    code = once()
    for delay in RETRY_DELAYS[:retries]:
        if code == 200:
            return code
        time.sleep(delay)
        code = once()
    return code


def fetch(url, timeout=30):
    try:
        with urlopen(Request(url), timeout=timeout) as response:
            return response.read().decode('utf-8', 'replace')
    except Exception:
        return ''


def load_config(atlas):
    path = REPO / 'configuration' / f'{atlas}.geojson'
    doc = json.loads(path.read_text())
    return doc['features'][0]['properties'] if 'features' in doc else doc


def public_outlets(props):
    """Outlets the source config declares public — what publish copies out
    (atlas_store.publishable_outlets, read from the source, not the built config)."""
    shared = config_checks.load_shared(REPO / 'configuration')['outlets']
    names = []
    for name, asset in (props.get('assets') or {}).items():
        template = shared.get(asset.get('config_def')) or {}
        if (asset.get('type') or template.get('asset_type')) != 'outlet':
            continue
        if 'public' in (config_checks.outlet_access(asset, shared) or []):
            names.append(name)
    return sorted(names)


def _js_const(html, name):
    """Parse one `const <name> = <json>;` value out of the generated page."""
    match = re.search(r'const %s = (\{.*?\});\s*\n' % re.escape(name), html, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None


def _source_url(value, base):
    """Resolve one source's URL if it is a relative reference, else None."""
    if not isinstance(value, str):
        return None
    # COG sources carry a cog:// prefix and a #color: fragment; webmap.js
    # resolves the middle against the document, so resolve it the same way.
    if value.startswith('cog://'):
        value = value[len('cog://'):].split('#', 1)[0]
    if value.startswith('../'):
        return urljoin(base, value)
    return None


def layer_urls_from(html, base):
    """The layer URLs a published webmap emits, resolved against its own page.

    Read out of the served HTML rather than reconstructed, because the point is
    to test what the browser will actually request.

    **Both** source collections are read. The generated page carries two: the
    MapLibre style's `sources` inside MAP_CONFIG, and COG_SOURCES beside it,
    which the COG protocol requires be added after load. Parsing only the first
    checked 7 of fhe's 10 layers and reported success — silently skipping the
    three COG rasters, which were the entire reason for rehearsing that atlas.
    """
    config = _js_const(html, 'MAP_CONFIG')
    cogs = _js_const(html, 'COG_SOURCES')
    if config is None and cogs is None:
        return None

    found = set()
    collections = list((config or {}).get('style', {}).get('sources', {}).values())
    collections += list((cogs or {}).values())
    for source in collections:
        if not isinstance(source, dict):
            continue
        for key in ('data', 'url'):
            resolved = _source_url(source.get(key), base)
            if resolved:
                found.add(resolved)
    return sorted(found)


def main():
    if len(sys.argv) != 2:
        print(f"usage: {Path(sys.argv[0]).name} <atlas>", file=sys.stderr)
        return 2
    atlas = sys.argv[1]
    cdn = os.environ.get('ATLAS_CDN_URL', 'https://next.fireatlas.org').rstrip('/')

    props = load_config(atlas)
    published = public_outlets(props)
    if not published:
        print(f"{RED}{atlas} has no public outlets — it publishes nothing{OFF}")
        return 1

    root = f"{cdn}/{atlas}/current"
    ok = True
    print(f"{BOLD}verifying {atlas} at {cdn}{OFF}")

    # 1. public entry points
    for outlet in published:
        # html and console emit all four role variants as subdirectories and
        # have no root index, so the public entry point is public/.
        entry = f"{outlet}/public" if outlet in ('html', 'console') else outlet
        code = status(f"{root}/outlets/{entry}/", retries=len(RETRY_DELAYS))
        mark = GREEN if code == 200 else RED
        print(f"  {mark}{code}{OFF}  outlets/{entry}/")
        ok &= code == 200

    # 2. role variants must never be public
    for outlet in ('html', 'console'):
        if outlet not in published:
            continue
        for variant in ('admin', 'internal', 'technical'):
            code = status(f"{root}/outlets/{outlet}/{variant}/")
            if code == 200:
                print(f"  {RED}LEAK{OFF} outlets/{outlet}/{variant}/ is public")
                ok = False

    # 3. the join: every layer URL the webmap emits
    if 'webmap' in published:
        base = f"{root}/outlets/webmap/"
        urls = layer_urls_from(fetch(base), base)
        if urls is None:
            print(f"  {YELLOW}note{OFF}  could not read MAP_CONFIG from the published webmap")
        elif not urls:
            print(f"  {YELLOW}note{OFF}  webmap emits no relative layer URLs")
        else:
            bad = [(u, status(u, retries=len(RETRY_DELAYS))) for u in urls]
            bad = [(u, c) for u, c in bad if c != 200]
            for url, code in bad:
                print(f"  {RED}{code}{OFF}  BROKEN {url[len(cdn) + 1:]}")
            if not bad:
                print(f"  {GREEN}200{OFF}  all {len(urls)} layer source(s) resolve")
            ok &= not bad

    # 4. protected layers must not be readable
    for layer in (props.get('dataswale') or {}).get('layers') or []:
        access = layer.get('access')
        if not access or 'public' in access or 'shareable' in access:
            continue
        name = layer['name']
        code = status(f"{root}/layers/{name}/{name}.geojson")
        if code == 200:
            print(f"  {RED}LEAK{OFF} protected layer {name} is public")
            ok = False

    print(f"{GREEN}{BOLD}verified{OFF}" if ok else f"{RED}{BOLD}FAILED{OFF}")
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
