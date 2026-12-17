# Handoff: stewardship_atlas-20261216-1604-outlet-access

- Repo / branch / HEAD: stewardship_atlas, `main`, `c304b3e` plus this wrap-up commit; pushed. Uncommitted and not from this session: `python/tests/test_easement_traverse.py`, `configuration/seeds/roundvalley.geojson`, `grange.geojson`, `documents/development/survey-ingest.md`, `scripts/easement_986_236/extended/`.
- Session: 2026-12-16, atlas list script, doubled landmarks, and removing the publish allowlist

## Where things stand
- **Deployed to prod:** `c304b3e` (CI run 49930563966, success).
- `scripts/list_atlases.py` prints the current atlases; it uses the same function as `/superadmin`.
- **OSM landmarks** are no longer doubled. `uppereelforum` (32) and `bsfd` (25) were rebuilt and checked. Both also got `show_user_location` and the SCS logo.
- **Cascading refreshes** work on the Fargate worker (missing `DAGSTER_HOME`); confirmed by those two rebuilds.
- **Publishing follows `access` alone.** The `cloud.outlets` allowlist is gone. No atlas has been published with the new code yet.
- The malformed `grange/regions` delta was deleted. The bucket is versioned, so it can be restored.

## Next step
Nothing is in flight. When Scot next publishes an atlas, run `scripts/verify_published.py <atlas>` afterwards. It reads the repo's config copy, which can lag S3. `uppereelforum` is a good first one; rebuild its console first so the logo shows.

## Open questions for Scot
1. **Private layers in PDFs:** what general rule does he want? On hold in #228. Publish only warns today.
2. **Round Valley:** the deleted `grange` delta held a "Round Valley" region with the same box as `uppereelforum`. If he wanted it in `grange`, it needs uploading again.

## Decisions this session
- **Drop the allowlist** (Scot): its two remaining uses were minor once a missing `access` meant "not published".
- **Don't extend the PDF check** (Scot): he doubts it's the right approach.
- **Access set in S3 and the repo copies:** westport `runbook` -> `internal` (Scot); kennedy `gazetteer`, scvfd `experimental_webmap`, abi_demo `biochar_webedit` -> `admin`.
- **westport and south_fork_eel `3dview` -> `internal`** (Claude, reported to Scot): they list layers that aren't declared public. Scot had OK'd publishing all the 3D views; the other five will publish.
- **Pushed straight to `main`** (Scot): no good way to look at code on staging yet (#271).

## Issues filed / relevant
- Filed: #276 access review for scvfd and westport; #277 `/create` configs fail our checks; #278 invalid-JSON create delta jams a layer (scvfd `poi`); #279 retry Overpass.
- Commented: #228, #271, #238 (sfm's doubled landmark), #184 (likely resolved, check before closing).

## Gotchas
- Don't rebuild `landmarks` on `sfm`: it's hand-drawn, and a rebuild wipes it.
- Other atlases' built configs still hold the old landmarks query until `atlas_config.py push --rebuild`. Rebuild the config before rebuilding landmarks.
- Run tests one file at a time; the full suite in one process reports about 220 false failures from leaked stubs.
- `/create` atlases have an empty `logo_url`, so a config rebuild drops the logo (#277).

## Verify state on pickup
- `git log -3 --oneline` and `git status -sb`
- `gh run list --branch main --limit 3`
- `.venv/bin/python3 scripts/list_atlases.py` (17 atlases on 2026-12-16)
