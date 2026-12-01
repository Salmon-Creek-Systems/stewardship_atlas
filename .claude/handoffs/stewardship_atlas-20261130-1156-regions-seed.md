# Handoff: stewardship_atlas-20261130-1156-regions-seed

- Repo / branch / HEAD: stewardship_atlas / main / 16d9cc0 (regions fix) + this wrapup commit; pushed
- Session: 2026-11-21, removing the whole-atlas bbox region (grange) and the code that created it

## Where things stand
- **grange:** bbox region `grange` (atlas_id 09885c55…) removed by hand from `staging/layers/regions/regions.geojson`. Backup: `regions.geojson.bak-20261121`. `/refresh_layer` (update mode) succeeded and webmap was re-materialized; the dropdown lists the 5 real regions. Grange has no runbook.
- **Code (16d9cc0):** deleted the block in `atlas.create()` that seeded regions with the bbox. Closes #188. New test `python/tests/test_atlas_create_regions.py` is server-only. On the box it passes with the new code and fails with the old.
- **Box has NOT pulled 16d9cc0.** Until it does, `/create` there still seeds the bbox region.

## Next step
Pull on the box, then hard-restart the webapp (CLAUDE.md "Service Operation"). Then work #242 if wanted.

## Open questions for Scot
1. **#242 scvfd/kennedy/napachar:** did these ever have real regions, or only the bbox? Is scvfd's `single_gate_region.geojson` meant to be its region?
2. **#241 shape:** should the by-id delete be a new delta action, or `delete` features that carry only `atlas_id`? And for the UI, point-click (#79) or the annotate selection preview (#198–201)?

## Decisions this session
- **Removed the special case instead of guarding it.** Scot: regions belongs in the starter kits like any other layer, so no special code. I had proposed "write empty only if missing"; his way is simpler and was adopted.
- Committed straight to main (Scot's choice). #188 closed by commit; the recovery work is a separate issue (#242).
- `default_atlas_regions.geojson` is no longer written; nothing read it.

## Issues filed / relevant
- #241 webedit: delete a feature without catching everything it touches (by-id / pick-to-delete)
- #242 Clean up bbox-only regions layers left by #188 (scvfd, kennedy, napachar)
- #188 closed by 16d9cc0

## Gotchas
- Webedit Delete removes **everything the drawn polygon intersects**, so it can't remove an enclosing polygon on its own.
- Westport is already recovered: 36 live regions, written 2026-09-21. Its "68" side files are the same 36 twice.
- `atlas` can't be imported locally (gspread). To run a server-only test without touching the live checkout: copy `/root/swales_dev/app/python` to `/tmp`, untar the changed files over it, run pytest there, then delete the copy.

## Verify state on pickup
- `git log --oneline -3` shows 16d9cc0 and the wrapup commit
- `ssh … 'sudo git -C /root/swales_dev/app log -1 --oneline'` shows whether the box has pulled
- `gh issue view 241 242 --json state`
