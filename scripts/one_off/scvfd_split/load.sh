#!/bin/bash
# load.sh ATLAS "rasters" "outlets"   (needs WORK=dir holding scvfd_src.geojson and rasters/)
a=$1; S=${WORK:?set WORK to a scratch directory}; export WORK; H=$(cd "$(dirname "$0")" && pwd); export AWS_PROFILE=atlas
cd "$H/../../.." || exit 1; PY=".venv/bin/python3 -W ignore"
job(){ $PY scripts/submit_job.py --env prod --poll 2 $a "$@" 2>&1 | grep -v "^submitted" | sed "s|^|[$*] |"; return ${PIPESTATUS[0]}; }
$PY scripts/atlas_config.py pull $a -o $S/$a.geojson || exit 1
$PY $H/build.py $a $S/$a.geojson $S/${a}_new.geojson || exit 1
$PY scripts/atlas_config.py push $a $S/${a}_new.geojson -m "layers and outlets moved from scvfd" --rebuild --yes 2>&1 | tail -1
$PY $H/rasters.py $a $2 || exit 1
vec=$($PY -c "import json;A=json.load(open('$S/${a}_new.geojson'))['features'][0]['properties']['assets'];print(' '.join(x['out_layer'] for x in A.values() if x.get('config_def')=='s3_geojson_inlet'))")
for l in $vec landmarks; do job refresh_layer layer=$l mode=rebuild cascade=false || echo "FAILED $l"; done
for o in $3; do job materialize asset=$o || echo "FAILED $o"; done
echo "LOAD DONE $a"
