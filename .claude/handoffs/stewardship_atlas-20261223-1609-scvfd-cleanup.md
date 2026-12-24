# Handoff: stewardship_atlas-20261223-1609-scvfd-cleanup

- Repo / branch / HEAD: stewardship_atlas / `main` / the `wrapup: handoff` commit on top of `b1e0d8c` (pushed). Uncommitted files that predate the session: `python/tests/test_easement_traverse.py`, `configuration/seeds/roundvalley.geojson`, `documents/development/survey-ingest.md`, `grange.geojson`, `scripts/easement_986_236/extended/`.
- Session: 2026-12-22 to 23, scvfd's failed publish, then splitting scvfd into three atlases. No application code changed.

## Where things stand
- **scvfd publishes again.** `2026-12-23_01-33-50` is live (published by a superadmin Refresh). Checked: webmap, 3dview and public console load without the removed layers; its source is the one left on staging. That publish also put the zoom bands from 2026-12-21 live.
- **Cause:** the private-layer map was 1,184 bytes against a 1,024-byte limit. It is now 497. The limit itself is not fixed (#297).
- **Removed from scvfd:** 19 layers (land, THP, easement, game, old mileage) plus `land_webmap` and `game_kit`. Data archived in `scvfd/staging/deleted_layers/`.
- **Moved to `experimental_webmap`, off `webmap`:** `circuit`, `miranda_to_kennedy`, `miranda_to_kennedy_smoothed`.
- **New atlases `land_clusters` and `evac_game`:** copied layers compared with scvfd's, all feature counts match; contours differ only by rounding (~10 cm). Loaded on staging only; their published versions hold starter content.

## Next step
Bump `overture_roads` in `configuration/shared_inlets_config.json` from `2026-10-21.0` (gone from S3) to `2026-12-16.0`: every new atlas gets no roads until then (#34; the other four pins are already moved). Then settle the approach for #297. Discuss both with Scot before coding.

## Open questions for Scot
1. **New atlases:** look over `land_clusters` and `evac_game` on staging; publish them?
2. **#297 approach:** one KeyValueStore entry per private layer; proposed, not approved.
3. **Copy job (#299):** does Scot want to write the dependency-graph walk?
4. **LRS and camera layers:** still in scvfd; a separate experimental atlas was deferred.
5. **scvfd zoom look:** water tank and hazard label zooms, and how sparse the map is below z13 (from the previous handoff).

## Decisions this session
- Clean up scvfd before fixing the code: it is customer-facing and was wanted anyway.
- No low hard limit on the number of layers in an atlas.
- Only the land and game atlases for now.
- Copies are static snapshots, not federation.

## Issues filed / relevant
- #297 Publish fails above about 27 private layers
- #298 A failed publish leaves a stray version in the catalog
- #299 Job to copy layers and outlets between atlases
- #300 Delete Layer leaves webedit pages and `visible_layers` entries
- Existing: #34 Overture pin, #167 `/create` hides inlet failures, #279 Overpass errors, #296 zoom-band rollout, #135 (scvfd `hydrants` has no data file)

## Gotchas
- Superadmin **Refresh publishes** whatever is in staging.
- scvfd's catalog still lists two versions that never published: `2026-12-22_23-30-55`, `2026-12-23_00-20-36` (#298). Stale webedit pages for removed layers remain too (#300). Neither cleanup is approved yet beyond the issues.
- `interest_FAKE.csv` owner interest in `land_clusters` is made up.
- The saved scripts in `scripts/one_off/scvfd_split/` had their paths changed when copied in and have not been run since. `scripts/map_page_probe.cjs` needs `playwright-core` and `EXE` set to a Chromium.
- The Bash tool is zsh: put job loops in a bash script.

## Verify state on pickup
- `git log -1 --oneline`
- `AWS_PROFILE=atlas aws s3 cp s3://scs-atlas-outlets-prod/scvfd/current.json -` → `2026-12-23_01-33-50` or later
- `.venv/bin/python3 scripts/list_atlases.py` includes `land_clusters` and `evac_game`
- `aws s3 ls s3://overturemaps-us-west-2/release/ --no-sign-request --region us-west-2`
