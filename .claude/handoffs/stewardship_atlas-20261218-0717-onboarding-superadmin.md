# Handoff: stewardship_atlas-20261218-0717-onboarding-superadmin

- Repo / branch / HEAD: stewardship_atlas, `claude/onboarding` merged into `main` (last code commit `f7b3ef3`, merged with `7cb4b55` from other sessions), plus this wrap-up commit; pushed. Run from a cloud (app) session: its AWS credentials don't work, so every AWS step was run by Scot on his laptop.
- Session: 2026-12-11 → 2026-12-18. Earlier: layer view, People panel, viewfinder (all merged, in CLAUDE.md). This handoff covers partner onboarding (#324) and the superadmin page.

## Where things stand (all deployed to prod; last deploy run 50207258193, green)
- **Partner onboarding:** `/superadmin` → **Generate Atlas Creation Link** → `/create?invite=…` wizard: name → admin account (*Me*, or *Someone else, by Google email* when an SCS admin drives on a call) → starting layers kit → define the area (Draw / Upload / Enter) and build → the intake Google Form in a popup while it builds. Used for a real onboarding on 2026-12-17; worked.
- **New atlases** get the road/creek zoom bands, the new road widths and `show_user_location` from their starter (shared templates `roads_banded`, `creeks_banded`, `overture_roads_banded`), and publish a first version at the end of the create job.
- **`/superadmin`:** per-atlas **Refresh** (rebuild the console, then publish), **Delete** (offline, data kept, `deleted.json` marker), **Restore**, **Delete permanently**.
- **Zoom bands on older atlases:** `scripts/one_off/apply_road_creek_zoom_bands.sh ATLAS [--yes]`. Run on errp_tenmile; Scot says it looks good and wants it on most older atlases eventually.

## Waiting on Scot
1. **Intake form response sheet.** Whoever owns the form (Tim) shares its response sheet (Viewer) with the gspread service account and sends the sheet id; then set `response_sheet_id` and `"require_form": true` in `configuration/onboarding.json` and start a deploy by hand (that file doesn't trigger one). With the check on, partners must fill the form in before Build.
2. **Deploy batching:** options A–D were offered (A `concurrency:` block that collapses rapid pushes, B add the starters and `onboarding.json` to the trigger paths, C `[skip ci]`, D manual-only). Recommended A+B; no answer yet. Nothing changed.
3. **Zoom bands on older atlases:** run the script per atlas, then publish. Never on scvfd, kennedy or gilhamhike (hand-edited roads, #200); the script refuses those and any atlas with non-inlet roads deltas.
4. **Help screenshots** (`scripts/help_screenshots.cjs`) for the new `/create` layout: deferred until the layout settles.

## Open issues
- **#287** onboarding without a Google account: other Cognito sign-in providers plus a non-Google intake form; fix both together.
- **#324** (in the other repo): onboarding shipped; may want a note.

## Decisions this session
- The intake form exists only for invites; plain `/create` stays scs-admin only. Its "Fire Atlas Link" question (prefilled with the atlas URL) is what the build matches on; "Proposed Fire Atlas Name" gets the full name (Scot).
- Nothing is emailed: invite links and the post-build sign-in link are copied and sent by hand (Scot; SES is still in sandbox).
- "Someone else, by Google email" rather than the QR phone handoff for now (Scot). The QR design is written up in #287's options.
- Deleted atlases are kept (marker), not removed; permanent delete is a second step (Scot).
- Superadmin Refresh = rebuild console + publish.
- One shared place for the zoom-band look; existing atlases opt in via the script, not by changing the plain templates.

## Gotchas
- **Refresh publishes whatever is in staging,** unpublished edits included (the confirm says so).
- **A console's version list lags by one:** it's baked in at build time, so the version a console is published in isn't listed; the badge reads the current version live.
- **The "Someone else" choice only appears after you sign in** (as yourself) in step 2. A private window starts signed out; that's expected.
- **Site assets:** `/create` (and `shared_utils.js`) are site assets: after changing `templates/create_atlas.html`, run `AWS_PROFILE=atlas .venv/bin/python3 scripts/publish_site_assets.py`. `7da8a8d` (another session) changed it after Scot's last publish; republish if that hasn't been done.
- **Deploy triggers:** `configuration/*_starter.json` and `onboarding.json` don't trigger a deploy by themselves; they ride along with the next one.
- **A new atlas with no motorway/trunk/primary road** shows no roads below zoom 10; run the zoom-band script with `--secondary-is-major` on it.
- **The deploy workflow has no `concurrency:` guard:** don't push to main while a deploy is running (see Waiting on Scot, 2).
- **`/superuser` isn't a page:** it's treated as an atlas name. The page is `/superadmin`.
- `test_set_federation` and two `test_atlas_geojson_format` cases fail without these changes too (pre-existing).

## Verify state on pickup
- `git log -3 --oneline` and `git status -sb`
- `.venv/bin/python3 scripts/make_invite.py --env prod --list` (invites and what they built)
- `cd python && ../.venv/bin/python3 -m pytest -q tests/test_onboarding.py tests/test_atlas_delete.py tests/test_road_bands.py` (needs fastapi for the route tests)
