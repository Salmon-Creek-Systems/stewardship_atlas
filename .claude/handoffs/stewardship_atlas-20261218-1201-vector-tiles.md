# Handoff: stewardship_atlas-20261218-1201-vector-tiles

- Repo / branch / HEAD: stewardship_atlas / main / see `git log -1` (this wrapup commit on top of f3f0c9e); pushed. Unrelated uncommitted files left alone: `python/tests/test_easement_traverse.py` (M), `configuration/seeds/roundvalley.geojson`, `documents/development/survey-ingest.md`, `grange.geojson`, `scripts/easement_986_236/extended/`.
- Session: 2026-12-17/18, vector PMTiles as an outlet; /create map with preview layers; grange switched to tiles.

## Where things stand
- **Built, deployed, verified headlessly:** `vector_tiles` outlet (`python/outlets_vector_tiles.py`, tippecanoe 2.79.0 built in the worker image, CI smoke-tiles a point), general `in_outlets` key (`map_style.tiled_layers/apply_tiles`, `outlets.webmap_json`), config checks (`config_checks.outlet_input_problems`), Dagster edges, publish rebuilding stale tiles on the worker (`atlas_job_runners._rebuild_stale_tiles`, S3 listing of `deltas/*/work/`), `map_style_json` outlet. Decision record: CLAUDE.md "Vector tiles are an outlet".
- **create_preview atlas** (Humboldt + Mendocino bbox) created and published with parcels/roads/creeks/buildings tiles (5–19 MB each); its `create_map/style.json` feeds the live /create page (Visibility panel with Go to + basemap, MapLibre 4.7.1, published via `publish_site_assets.py`).
- **grange** switched: `tiles` outlet over roads+creeks, `in_outlets` on webmap + private_webmap. Opening view downloads ~50 KB of tiles instead of 45 MB GeoJSON.
- Fixed on the way: Overture 2026-08-19.0 pins → 2026-12-16.0 (buildings/addresses/roads_overture/trails); `atlas_config.py push --rebuild` now rebuilds with an unchanged source; legend "Only rendered" refreshes on idle for tiled maps.

## Next step
Pick up #293 (south_fork_eel creeks + buildings): check `deltas/{creeks,buildings}/work/` for hand edits, check popup fields, insert the `tiles` asset + `in_outlets` lines into the pulled S3 source, `atlas_config.py push --rebuild`, materialize webmaps (target=box), publish, then `scripts/webmap_tiles_probe.cjs`.

## Open questions for Scot
1. **westport tile settings (#294):** contours/landslides/tsunami need settings — shared template or westport's own `layer_settings`?
2. **create preview styling:** red building fills dominate the /create preview; tone down in create_preview's config?
3. **Lambda publish (#295):** worth the submit-time check to skip the worker cold start when nothing tiled changed?

## Decisions this session
- Tiles are an **outlet**, not a second form of a layer (Scot: layers stay GeoJSON/GeoParquet as the one internal form). I had first proposed a layer form; he argued against it.
- `in_outlets` is a **general** key (Scot's suggestion over `tiles_from`); layer definitions say nothing about tiles; each consumer opts in; several tiles outlets allowed per atlas, no two covering one layer per consumer.
- An outlet can't be more open than its inputs (Scot: not a design case to allow).
- Published versions must be consistent with themselves: publish rebuilds tiles downstream of changed layers, using the Dagster graph rather than a new dependency description (Scot).
- Option A: don't tile hand-edited layers yet; webedit never uses tiles. An admin-only untiled webmap for editing is a remembered option, not built.
- Each atlas tiles its own layers; never read create_preview's tiles. Work directly on main (Scot).
- Deviation I made, flagged to Scot: tiled atlases always publish on the worker (#295).

## Issues filed / relevant
- #291 Publish should rebuild outlets that draw layer data in (PDFs, GeoPackage, sqldb)
- #292 Overlook's "changes since the last release" reads the unhydrated delta archive
- #293 Vector tiles for south_fork_eel's creeks and buildings
- #294 Vector tiles for westport's contours, landslides and tsunami (need settings)
- #295 Publish of an atlas with tiles always runs on the worker

## Gotchas
- **The delta archive `deltas/*/work/` is never hydrated** into a session; read its names from S3.
- **Re-dumping an atlas source JSON reformats the whole file;** insert lines instead (grange was pushed twice to restore formatting).
- **Overture keeps ~2 releases;** pins break monthly ("No files found").
- **Two CI deploys at once collide** ("UPDATE_IN_PROGRESS"); rerun the failed one after the other finishes.
- **The legend library's "Only rendered"** updates on moveend before tiles load; tiled maps need the idle refresh.
- **Playwright `text=Draw Area`** matches the DRAW AREA heading; click `#draw-btn`.
- **Auto mode blocked building tippecanoe locally;** its real-tiling test only runs in the worker image.

## Verify state on pickup
- `git log --oneline -8` (7da8a8d … f3f0c9e + wrapup)
- `curl -s https://fireatlas.org/create_preview/current/outlets/create_map/style.json | head -c 200`
- `AWS_PROFILE=atlas aws s3 ls s3://scs-atlas-outlets-prod/grange/current/outlets/tiles/`
- `curl -s https://fireatlas.org/local/create/index.html | grep -c CREATE_MAP_STYLE_URL` (expect 3)
