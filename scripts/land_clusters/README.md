# Land-protection clusters prototype (`land_clusters` atlas)

The layers moved from scvfd to their own atlas, `land_clusters`, on 2026-12-22.
Roads, creeks and buildings below still come from scvfd, the edited originals.

One-off prototype, see `documents/development/atlas-clustering-design.md` §10.1.
Not general code: copy and edit for another atlas, and generalize only then.

**The interest data in `interest_FAKE.csv` is made up** to exercise the lenses
(a declined owner on a choke point, interested owners, owners whose interest
doesn't matter). Never present it as real.

## Run

```bash
W=/some/work/dir; R=$(git rev-parse --show-toplevel); PY=$R/.venv/bin/python3   # needs geopandas, rasterio, networkx

# inputs
aws s3 cp s3://scs-atlas-private-prod/shared/humboldt_parcels.geojson $W/ --profile atlas
for l in creeks buildings roads; do
  aws s3 cp s3://scs-atlas-private-prod/scvfd/staging/layers/$l/$l.geojson $W/ --profile atlas; done
aws s3 cp s3://scs-atlas-private-prod/land_clusters/staging/layers/thp_boundaries/thp_boundaries.geojson $W/ --profile atlas
# canopy: NLCD/USFS Tree Canopy Cover 2021, clipped server-side (EPSG:5070, X/Y axes)
curl -o $W/tcc.tif "https://www.mrlc.gov/geoserver/mrlc_download/wcs?service=WCS&version=2.0.1&request=GetCoverage&coverageId=mrlc_download__nlcd_tcc_conus_2021_v2021-4&subset=X(-2331455,-2311684)&subset=Y(2244911,2262972)&format=image/geotiff"
# protected land: CPAD holdings and CCED easements, bbox + ~2 km
G="-124.03,40.13,-123.80,40.29"; Q="query?where=1%3D1&geometry=$G&geometryType=esriGeometryEnvelope&inSR=4326&spatialRel=esriSpatialRelIntersects&outFields=*&outSR=4326&f=geojson"
curl -o $W/cpad.geojson "https://gis.cnra.ca.gov/arcgis/rest/services/Boundaries/CPAD_AgencyLevel/MapServer/0/$Q"
curl -o $W/cced.geojson "https://gis.cnra.ca.gov/arcgis/rest/services/Boundaries/CCED_AccessType/MapServer/0/$Q"

$PY $R/scripts/land_clusters/build_graph.py $W
$PY $R/scripts/land_clusters/run.py $W --interest $R/scripts/land_clusters/interest_FAKE.csv

# load into land_clusters (layers + assets already in its config)
L="land_parcels land_forest land_riparian land_burn land_egress land_forest_keystones land_riparian_keystones land_burn_keystones land_egress_keystones"
for l in $L protected_areas; do
  aws s3 cp $W/$l.geojson s3://scs-atlas-private-prod/land_clusters/imports/ --profile atlas; done
for l in $L protected_areas; do
  $PY $R/scripts/submit_job.py --env prod land_clusters refresh_layer layer=$l mode=rebuild cascade=false; done
$PY $R/scripts/submit_job.py --env prod land_clusters materialize asset=land_webmap
```

Canopy only needs loading once: `materialize asset=canopy_cover target=box`, then apply
the raster delta by hand (no job does it, #187: `dataswale_geojson.refresh_raster_layer`
in a session), then `materialize asset=canopy_cover_cog target=box`.

## Files

- `build_graph.py`: geometry → `graph.json` (parcel attributes, shared-boundary and
  creek-frontage edges, perennial reach network, road graph with exits and each
  parcel's access road) plus `parcels_base.geojson`, `roads_base.geojson`,
  `protected_areas.geojson`, `canopy_cover.tif`.
- `lenses.py`: four lenses, each with `include`/`exclude` eligibility lists. Working
  forest (option 7) and burn/grazing: components of shared boundaries, big ones split
  by Louvain. Riparian corridor (option 8): runs of covered reaches across short gaps.
  Shared egress: dominator tree of the road graph. Keystones: `critical`, `bridge`,
  `gap` (parcels) and `bottleneck` (road segments), each with a reason. networkx only;
  tested by `python/tests/test_land_clusters.py`.
- `run.py`: runs the lenses and writes one parcels layer and one keystone-outline layer
  per lens, plus `land_parcels` (shared attributes). Paint values (`color`, `opacity`
  by score band, `line_color`, `vector_width`) are precomputed so the layer config
  just reads them.
