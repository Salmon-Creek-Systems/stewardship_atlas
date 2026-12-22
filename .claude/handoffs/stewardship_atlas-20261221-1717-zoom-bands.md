# Handoff: stewardship_atlas-20261221-1717-zoom-bands

- Repo / branch / HEAD: stewardship_atlas, `main`, work in `23be413` (pushed). The uncommitted files (`test_easement_traverse.py`, `roundvalley.geojson`, `survey-ingest.md`, `grange.geojson`, `easement_986_236/extended/`) predate this session.
- Session: 2026-12-21, road/creek zoom bands on scvfd

## Where things stand
- **scvfd staging** has the bands, plus house numbers (`buildings` labels) from z13. Six maps re-materialized; `webmap` and `private_webmap` checked headlessly z9 to z15.5. Style only: no roads rebuild, hand edits kept.
- **Not published.** `current` is still `2026-12-18_21-32-52`. Scot publishes after looking.
- **Script check fixed:** `apply_road_creek_zoom_bands.sh` now sees applied edits in `deltas/roads/work/`. Tests in `test_road_bands.py`.
- The push started a prod deploy (run 50942962334), still running at wrap-up. No app code changed.

## Next step
Ask whether Scot published scvfd. Then #296: build the style-only option using `class` in `road_creek_zoom_bands.py`, and try it on kennedy, staging only.

## Open questions for Scot
1. **Water tank and hazard names on scvfd:** still from z10 and cluttered. Move to z13 too?
2. **Sparse below z13:** only 101, a few collectors and larger creeks show. OK for scvfd?

## Decisions this session
- scvfd road bands by county `FUNCTIONAL`: arterials z8, collectors z10, local, private and hand-drawn z13, Unclassified z15 (Scot; private at z13 because it's a fire department).
- The rest of the rollout is an issue, not more work this session.

## Issues filed / relevant
- #296 Roll the road/creek zoom bands out to the remaining older atlases (per-atlas status and caveats)
- #200 rebuild drops hand edits; #283 labels ignore the bands

## Gotchas
- scvfd's `configuration/scvfd.geojson` differs from the S3 source and was not synced. Pull from S3.
- scvfd's 2D road widths now come from `FUNCTIONAL`, so webedit's STREETTYPE width has no effect there.
- macOS bash 3.2 breaks on an unpaired apostrophe in a heredoc inside `$(...)`.

## Verify state on pickup
- `gh run view 50942962334` (deploy finished?)
- `aws s3 cp s3://scs-atlas-outlets-prod/scvfd/current.json - --profile atlas` (published since?)
- `cd python && ../.venv/bin/python3 -m pytest -q tests/test_road_bands.py`
