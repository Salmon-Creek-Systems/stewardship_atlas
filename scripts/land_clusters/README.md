# Land-protection clusters prototype (scvfd)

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
for l in creeks buildings thp_boundaries; do
  aws s3 cp s3://scs-atlas-private-prod/scvfd/staging/layers/$l/$l.geojson $W/ --profile atlas; done
# canopy: NLCD/USFS Tree Canopy Cover 2021, clipped server-side (EPSG:5070, X/Y axes)
curl -o $W/tcc.tif "https://www.mrlc.gov/geoserver/mrlc_download/wcs?service=WCS&version=2.0.1&request=GetCoverage&coverageId=mrlc_download__nlcd_tcc_conus_2021_v2021-4&subset=X(-2331455,-2311684)&subset=Y(2244911,2262972)&format=image/geotiff"
# protected land: CPAD holdings and CCED easements, bbox + ~2 km
G="-124.03,40.13,-123.80,40.29"; Q="query?where=1%3D1&geometry=$G&geometryType=esriGeometryEnvelope&inSR=4326&spatialRel=esriSpatialRelIntersects&outFields=*&outSR=4326&f=geojson"
curl -o $W/cpad.geojson "https://gis.cnra.ca.gov/arcgis/rest/services/Boundaries/CPAD_AgencyLevel/MapServer/0/$Q"
curl -o $W/cced.geojson "https://gis.cnra.ca.gov/arcgis/rest/services/Boundaries/CCED_AccessType/MapServer/0/$Q"

$PY $R/scripts/land_clusters/build_graph.py $W
$PY $R/scripts/land_clusters/run.py $W --interest $R/scripts/land_clusters/interest_FAKE.csv

# load into scvfd (layers + assets already in its config)
for f in land_parcels.geojson protected_areas.geojson canopy_cover.tif; do
  aws s3 cp $W/$f s3://scs-atlas-private-prod/scvfd/imports/$f --profile atlas; done
$PY $R/scripts/submit_job.py --env prod scvfd refresh_layer layer=land_parcels mode=rebuild cascade=false
$PY $R/scripts/submit_job.py --env prod scvfd materialize asset=land_webmap
```

Canopy only needs loading once: `materialize asset=canopy_cover target=box`, then apply
the raster delta by hand (no job does it, #187: `dataswale_geojson.refresh_raster_layer`
in a session), then `materialize asset=canopy_cover_cog target=box`.

## Files

- `build_graph.py`: geometry → `graph.json` (parcel attributes, shared-boundary and
  creek-frontage edges, perennial reach network) plus `parcels_base.geojson`,
  `protected_areas.geojson`, `canopy_cover.tif`.
- `lenses.py`: the two lenses, option 7 (working-forest easement: components, big ones
  split by Louvain) and option 8 (riparian corridor: runs of covered reaches across
  short gaps). Keystones: `critical` (cluster fails without it), `bridge` (splits it,
  largest piece under 75%), `gap` (non-member whose land joins clusters or fills a gap).
  networkx only; tested by `python/tests/test_land_clusters.py`.
- `run.py`: runs both lenses and writes `land_parcels.geojson` with `o7_*`/`o8_*`
  properties, including precomputed `color`/`opacity`/`line_color`/`line_width` that
  `land_webmap`'s option switcher paints from.
