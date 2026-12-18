#!/usr/bin/env bash
# Build STAC Browser (radiantearth/stac-browser) into templates/stac_browser/,
# the copy publish_site_assets.py serves at https://fireatlas.org/local/stac/.
#
# It is a static client: it reads the published STAC catalogs
# ({atlas}/catalog/catalog.json, and the site catalog catalog/catalog.json) in
# the browser, from the same origin, so no server and no CORS are involved.
# The console's Data section links it with #/external/<catalog URL>.
#
# The build is committed (no source maps). Rebuild only to change the version
# or a setting, then run scripts/publish_site_assets.py.
#
#   scripts/build_stac_browser.sh            # needs node + npm (~/.local/node/bin)
set -euo pipefail

VERSION=v5.2.1
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$REPO_ROOT/templates/stac_browser"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

git clone --quiet --depth 1 --branch "$VERSION" \
    https://github.com/radiantearth/stac-browser.git "$WORK/src"
cd "$WORK/src"
npm ci --no-audit --no-fund --loglevel=error

# Hash routing because S3 can't rewrite paths; served under /local/stac/.
SB_catalogUrl="https://fireatlas.org/catalog/catalog.json" \
SB_catalogTitle="Fire Atlas" \
SB_historyMode=hash \
SB_pathPrefix=/local/stac/ \
    npm run build

rm -rf "$OUT"
mkdir -p "$OUT"
(cd dist && find . -type f ! -name '*.map' ! -name '.htaccess' -print0 \
    | xargs -0 -I{} rsync -R {} "$OUT/")
echo "$VERSION" > "$OUT/VERSION"
echo "built STAC Browser $VERSION into $OUT ($(find "$OUT" -type f | wc -l | tr -d ' ') files)"
