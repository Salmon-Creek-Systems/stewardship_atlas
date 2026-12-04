# Handoff: stewardship_atlas-20261204-1413-ros-survey

- Repo / branch / HEAD: stewardship_atlas / main / 92247bc (+ this wrapup commit), pushed.
  **Uncommitted on purpose (Scot: "let's wait"):** `scripts/easement_986_236/extended/`,
  `documents/development/survey-ingest.md`, `python/tests/test_easement_traverse.py` (TestRos2533*).
- Session: 2026-12-04, Record of Survey Bk 25 pp 32–34 (McKee & Sons 1969) vs the THP haul route.

## Where things stand
- Neighbors' photos (3) → transcribed courses (A35–80, D1–38, B49–103) → placed from the two
  monument ties → matched to county roads → map + one GeoJSON. Full write-up:
  `scripts/easement_986_236/extended/README.md` (method, results, parcels, caveats, rerun commands,
  "doing another survey" recipe).
- Result: Road D1–38 + A35–45 = ~2.25 mi of Lower Samuels Ranch Rd on the route (median 16–19 ft,
  no fit). North ~1.3 mi of LSR and all of Serendipity are uncovered; A35→Thomas (~1,800 ft) is
  probably A26–34 on sheet 1 (table not photographed). 13 assessor parcels in the 70-ft ROW.
- Map: `extended/output/ros_25_33_map.{png,html}` (collapsible panels, parcels + APNs, "?" points
  for every assumption). Tests 15/15 pass.
- `documents/development/survey-ingest.md`: exploration of generalizing (model extracts courses →
  deterministic discrete search + rigid fit → DuckDB spatial overlay). Not a plan.
- Duplicate atlas-clustering doc removed; the doc was already upstream (a77e379), pull now clean.

## Next step
Wait for Scot. Likely: commit `extended/` + survey-ingest.md + tests when he says; or, if neighbors
bring sheet 1's course table, add A1–34/B1–48/Road C to the CSV and rerun.

## Open questions for Scot
1. **Commit** — when to commit the uncommitted files above.
2. **Atlas layer** — load `extended/output/ros_25_33.geojson` into scvfd? Cutover is done (see
   `add6516` runbook); old load steps in `easement_986_236.py` ATLAS_STEPS hit `:9000` — confirm the
   new path first.
3. **Survey-ingest** — discuss the doc's five questions; Scot may want to write the placement
   search / network adjustment himself (offer again).
4. **Unfiled issue candidates** (Scot declined to file now): load ros_25_33 layer post-cutover;
   `easement_986_236.py` ROADS_URL now returns a login page — read S3; survey-ingest extraction spike.

## Decisions this session
- Keep everything under `extended/` for now; "it all belongs somewhere else anyhow" (Scot).
- Map is a suggestion for lawyers to check deeds; mark questionable course/road assignments and
  possible shifts on the map as numbered "?" points rather than resolving them (Scot).
- Junction choices resolved by testing alternatives against roads: D starts at end of A45 (not A44,
  73 ft vs 16 ft); ¼-corner tie at end of B90 (not B91).
- Stdlib-only script (no shapely locally); reuses `../easement_986_236.py` helpers.

## Gotchas
- `fireatlas.org/{atlas}/staging/layers/...` returns a CloudFront login HTML (200). Read
  `s3://scs-atlas-private-prod/{atlas}/staging/layers/` and `.../shared/humboldt_parcels.geojson`
  with `--profile atlas`. scvfd's `parcels` layer is address-derived, not assessor parcels.
- BLM PLSS quarter-quarter `FRSTDIVNO` is zero-padded (`04`); north-tier sections have lots.
- Pure-Python nearest-road over all segments was too slow (>10 min) — use the SegIndex grid.
- Uncovered length along road (6,920 ft) ≠ straight-line (5,055 ft); quote along-road.

## Verify state on pickup
- `git log -1 --oneline` (wrapup commit on main); `git status --short` shows the 3 uncommitted paths.
- `cd python && python3 -m pytest tests/test_easement_traverse.py -q` → 15 passed.
- `ls scripts/easement_986_236/extended/output/` → map png/html + ros_25_33.geojson.
