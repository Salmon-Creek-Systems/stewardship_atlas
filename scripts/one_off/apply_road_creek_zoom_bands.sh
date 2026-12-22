#!/usr/bin/env bash
# Apply the 2026-12-16 road/creek zoom bands (road_creek_zoom_bands.py) to one
# atlas, end to end: check, pull, edit, push, rebuild roads, re-materialize the
# map pages. Publishing is left to you.
#
#     scripts/one_off/apply_road_creek_zoom_bands.sh errp_tenmile          # asks before the push
#     scripts/one_off/apply_road_creek_zoom_bands.sh errp_tenmile --yes    # no questions (a Claude session)
#
# Options: --yes, --env staging|prod (default prod), --secondary-is-major /
# --highways-are-major (override the automatic choice below).
#
# Stops before changing anything if:
#   * the atlas is scvfd, kennedy or gilhamhike (hand-edited roads, #200), or
#   * its roads layer has any delta, applied (work/) or not, that isn't from the
#     public_roads inlet (a roads rebuild drops hand edits).
# It picks --secondary-is-major itself when the roads layer has no motorway,
# trunk or primary road, so the zoomed-out map isn't empty.
#
# Needs the repo .venv (boto3) and the `atlas` AWS profile (override with AWS_PROFILE).
set -euo pipefail

cd "$(dirname "$0")/../.."
PY=.venv/bin/python3
export AWS_PROFILE="${AWS_PROFILE:-atlas}"

ATLAS="${1:?usage: $0 ATLAS [--yes] [--env staging|prod] [--secondary-is-major|--highways-are-major]}"
shift
YES=""
ENV=prod
MAJOR=auto
while [ $# -gt 0 ]; do
    case "$1" in
        --yes) YES=--yes ;;
        --env) ENV="$2"; shift ;;
        --secondary-is-major) MAJOR=secondary ;;
        --highways-are-major) MAJOR=highways ;;
        *) echo "unknown option $1" >&2; exit 2 ;;
    esac
    shift
done

case "$ATLAS" in
    scvfd|kennedy|gilhamhike)
        echo "Refusing: $ATLAS has hand-edited roads, and the roads rebuild would drop them (#200)." >&2
        exit 1 ;;
esac

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "== 1. Checking $ATLAS ($ENV): roads deltas and road classes"
MAJOR_FLAG="$("$PY" - "$ATLAS" "$ENV" "$MAJOR" <<'EOF'
import json, sys
import boto3
sys.path.insert(0, 'scripts/one_off')
from road_creek_zoom_bands import hand_edits
atlas, env, major = sys.argv[1:4]
bucket = f'scs-atlas-private-{env}'
s3 = boto3.client('s3')

def keys(prefix):
    out = []
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=prefix):
        out += [o['Key'] for o in page.get('Contents', [])]
    return out

if not keys(f'{atlas}/staging/atlas.geojson'):
    sys.exit(f'No atlas named {atlas} in {bucket}.')

# Hand edits are deltas from any source but the inlet. Applied ones are in work/.
# (No unpaired apostrophes in here: macOS bash 3.2 misreads them inside a heredoc.)
prefix = f'{atlas}/staging/deltas/roads/'
deltas = [k[len(prefix):] for k in keys(prefix) if not k.endswith('/')]
other = hand_edits(deltas)
if other:
    sys.exit('Stopping: roads has deltas a rebuild would drop:\n  ' + '\n  '.join(other))
print(f'   {len(deltas)} roads delta(s), all from public_roads: safe to rebuild', file=sys.stderr)

if major != 'auto':
    print('--secondary-is-major' if major == 'secondary' else '')
    sys.exit(0)
classes = {}
for key in keys(f'{atlas}/staging/layers/roads/'):
    if key.endswith('.geojson'):
        fc = json.loads(s3.get_object(Bucket=bucket, Key=key)['Body'].read())
        for f in fc.get('features', []):
            c = (f.get('properties') or {}).get('class') or '(none)'
            classes[c] = classes.get(c, 0) + 1
print('   road classes: ' + ', '.join(f'{c} {n}' for c, n in sorted(classes.items(), key=lambda x: -x[1])),
      file=sys.stderr)
if not any(classes.get(c) for c in ('motorway', 'trunk', 'primary')):
    print('   no motorway/trunk/primary: secondary roads will show zoomed out too', file=sys.stderr)
    print('--secondary-is-major')
else:
    print('')
EOF
)"

echo "== 2. Pulling the config and applying the zoom bands ${MAJOR_FLAG:+($MAJOR_FLAG)}"
"$PY" scripts/atlas_config.py pull "$ATLAS" -o "$WORK/before.geojson"
"$PY" scripts/one_off/road_creek_zoom_bands.py "$WORK/before.geojson" "$WORK/after.geojson" $MAJOR_FLAG

echo "== 3. Pushing it (and rebuilding the built config)"
"$PY" scripts/atlas_config.py push "$ATLAS" "$WORK/after.geojson" \
    -m "road/creek zoom bands" --rebuild $YES

echo "== 4. Rebuilding roads (the new widths are set at import)"
"$PY" scripts/submit_job.py --env "$ENV" "$ATLAS" refresh_layer \
    layer=roads mode=rebuild cascade=false target=box

echo "== 5. Re-materializing the map pages"
FAILED=""
for asset in webmap webedit 3dview; do
    echo "-- $asset"
    # An atlas without one of these (no 3dview, say) just skips it.
    "$PY" scripts/submit_job.py --env "$ENV" "$ATLAS" materialize asset="$asset" target=box \
        || FAILED="$FAILED $asset"
done
if [ -n "$FAILED" ]; then
    echo "Note: these didn't materialize (check the job output above):$FAILED"
fi

echo
echo "Done. Check https://fireatlas.org/$ATLAS/staging/outlets/webmap/ zoomed out and in,"
echo "then publish from the admin console (or: $PY scripts/submit_job.py --env $ENV $ATLAS publish)."
