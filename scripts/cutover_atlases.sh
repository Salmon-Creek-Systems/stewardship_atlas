#!/usr/bin/env bash
#
# Build, publish and verify atlases on a cloud environment: the cutover
# runbook's step C6 (documents/cloud_native_plan.md, 4e), and its staging
# rehearsal (P2).
#
#   scripts/cutover_atlases.sh --env staging --seed kennedy     # rehearse one
#   scripts/cutover_atlases.sh --env staging --seed --all       # rehearse all 13
#   scripts/cutover_atlases.sh --env prod --all                 # cutover day, after C2's seed
#   scripts/cutover_atlases.sh --env staging --dry-run kennedy  # print the commands
#
# For each atlas:
#   0. (--seed) seed S3 from the box's on-disk atlas
#   1. push configuration/{atlas}.geojson and rebuild atlas_config.json
#   2. materialize webmap, then console, as jobs on the jobs Lambda
#   3. publish, as a job
#   4. verify_published.py through CloudFront
#
# It runs on the laptop. Steps 0-1 run on the box over ssh, because the seed
# reads the box's disk and the config rebuild imports `atlas`, which the laptop
# can't. Steps 2-4 run here, because the box's role can't send to the jobs
# queue. The box checkout must be at this checkout's HEAD: the push reads
# configuration/ there.
#
# One atlas failing doesn't stop the others; a summary with per-step times is
# printed at the end, and the exit status is 1 if any atlas failed. On cutover
# day the seed is not per atlas: C2 runs `seed_atlas.py --all` once, right
# after the freeze, so run this without --seed.
#
# Needs: the `atlas` AWS profile (for submit_job.py), ~/.ssh/SCSProd.pem.

set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BOX="${BOX:-ubuntu@54.241.152.98}"
BOX_KEY="${BOX_KEY:-$HOME/.ssh/SCSProd.pem}"
PYTHON="${PYTHON:-$REPO/.venv/bin/python3}"

ENV_NAME="" SEED=0 ALL=0 DRY=0 CDN=""
ATLASES=()
while [ $# -gt 0 ]; do
  case "$1" in
    --env) ENV_NAME="$2"; shift 2 ;;
    --seed) SEED=1; shift ;;
    --all) ALL=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --cdn) CDN="$2"; shift 2 ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) ATLASES+=("$1"); shift ;;
  esac
done

# Per environment: the box checkout and env file the remote steps use, and the
# host verify_published checks. Prod's checkout is the live one, which C5 pulls
# to main; its env file is staged in P7. Before DNS moves (C7), verify prod
# with --cdn https://<distribution>.cloudfront.net.
case "$ENV_NAME" in
  staging)
    BOX_REPO=/root/swales_phase3
    BOX_ENV=/etc/atlas-worker-staging.env
    CDN="${CDN:-https://d1y2f6bmf8ds3m.cloudfront.net}" ;;
  prod)
    BOX_REPO=/root/swales_dev/app
    BOX_ENV=/etc/atlas-worker.env
    CDN="${CDN:-https://fireatlas.org}" ;;
  *) echo "usage: $(basename "$0") --env staging|prod [--seed] [--dry-run] [--cdn URL] (--all | atlas...)" >&2
     exit 2 ;;
esac

if [ "$ALL" = 1 ]; then
  # The list the code and tests use, so this can't drift from it.
  # (a read loop, not mapfile: macOS ships bash 3.2)
  while read -r a; do ATLASES+=("$a"); done < <(cd "$REPO/python" && "$PYTHON" -c \
    'from config_checks import ACTIVE_ATLASES; print("\n".join(ACTIVE_ATLASES))')
fi
[ "${#ATLASES[@]}" -gt 0 ] || { echo "no atlases given (name some, or --all)" >&2; exit 2; }

run() {  # print, and run unless --dry-run
  echo "    \$ $*"
  [ "$DRY" = 1 ] || "$@"
}

on_box() {  # a command in the box checkout, as root, with the env file loaded
  run ssh -o ConnectTimeout=15 -i "$BOX_KEY" "$BOX" \
    "sudo bash -c 'set -a; . $BOX_ENV; set +a; cd $BOX_REPO && $1'"
}

has_asset() {  # atlas asset: does the repo config declare it?
  "$PYTHON" - "$REPO/configuration/$1.geojson" "$2" <<'EOF'
import json, sys
doc = json.load(open(sys.argv[1]))
props = doc['features'][0]['properties'] if 'features' in doc else doc
sys.exit(0 if sys.argv[2] in (props.get('assets') or {}) else 1)
EOF
}

job() {  # atlas kind [k=v...]
  run "$PYTHON" "$REPO/scripts/submit_job.py" --env "$ENV_NAME" "$@"
}

# The box must run the code and configs this checkout has.
LOCAL_HEAD=$(git -C "$REPO" rev-parse HEAD)
if [ "$DRY" = 0 ]; then
  BOX_HEAD=$(ssh -o ConnectTimeout=15 -i "$BOX_KEY" "$BOX" "sudo git -C $BOX_REPO rev-parse HEAD")
  if [ "$BOX_HEAD" != "$LOCAL_HEAD" ]; then
    echo "box $BOX_REPO is at ${BOX_HEAD:0:7}, this checkout at ${LOCAL_HEAD:0:7}; pull there first" >&2
    exit 1
  fi
fi

SUMMARY=()
FAILED=0
for atlas in "${ATLASES[@]}"; do
  echo "== $atlas ($ENV_NAME)"
  times="" failed_step=""
  step() {  # name, then the command; records its time, stops the atlas on failure
    local name="$1"; shift
    [ -n "$failed_step" ] && return
    local start=$SECONDS
    echo "  -- $name"
    if ! "$@"; then failed_step="$name"; fi
    times+=" $name=$((SECONDS - start))s"
  }

  [ "$SEED" = 1 ] && step seed on_box "python3 scripts/seed_atlas.py $atlas"
  step config on_box "python3 scripts/atlas_config.py push $atlas configuration/$atlas.geojson \
    -m \"cutover_atlases.sh $ENV_NAME ${LOCAL_HEAD:0:7}\" --rebuild --yes"
  # Not every atlas has both (abi_demo has no webmap).
  for asset in webmap console; do
    if has_asset "$atlas" "$asset"; then
      step "$asset" job "$atlas" materialize asset="$asset"
    else
      echo "  -- $asset: none in $atlas, skipped"
    fi
  done
  step publish job "$atlas" publish
  step verify run env ATLAS_CDN_URL="$CDN" "$PYTHON" "$REPO/scripts/verify_published.py" "$atlas"

  if [ -n "$failed_step" ]; then
    SUMMARY+=("FAIL  $atlas at $failed_step:$times"); FAILED=1
  else
    SUMMARY+=("ok    $atlas:$times")
  fi
done

echo
echo "== summary ($ENV_NAME)"
printf '%s\n' "${SUMMARY[@]}"
exit $FAILED
