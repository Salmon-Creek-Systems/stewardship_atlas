# Handoff: stewardship_atlas-20261217-2022-console-stac

- Repo / branch / HEAD: stewardship_atlas / `main` / the `wrapup: handoff …` commit on top of 336d3d2 (pushed). Unrelated uncommitted work left alone: `python/tests/test_easement_traverse.py`, `configuration/seeds/roundvalley.geojson`, `documents/development/survey-ingest.md`, `grange.geojson`, `scripts/easement_986_236/extended/`.
- Session: 2026-12-17, console sidebar/help cleanup, admin Atlas Area panel, self-hosted STAC Browser.

## Where things stand
- **Sidebar (6eece65):** the old collapsible "Help" section is now a plain **About This Atlas** heading (not collapsible): About, **Help ▾** (collapsible, starts open: Getting Started, User Manual, Admin Manual, All Help Topics), Internal, Admin, Contact. Same on the mobile Help tab. Getting Started is `audience: user`, `section: viewing`, pinned first on `/help` (`help_docs.PINNED_FIRST`).
- **Help lists removed** from the admin and internal consoles' main panel. To keep #323's live links, the sidebar help links add `?atlas=` and `help_atlas.js` passes it on to the index's links.
- **Admin Atlas Area panel:** USGS Topo map (pan/zoom only) of `dataswale.bbox` plus a browser-built `{atlas}_area.geojson` download (`outlets.atlas_area_feature`; tests in `python/tests/test_atlas_area.py`).
- **STAC Browser (336d3d2):** v5.2.1 committed in `templates/stac_browser/`, published to `/local/stac/` (live, 200). Console Downloads section renamed **Data**; on internal/admin consoles, after a first publish, it opens with **Browse STAC Catalog**. Wrapup commit adds help page `documents/help/browse_stac.md` (the Data **?** now points at it), a User Manual link, and `scripts/stac_browser_probe.cjs`.
- **Rolled out:** prod deploys succeeded; site assets published; **only grange's console** re-materialized and checked (`staging/outlets/console/admin/index.html` has the area panel, Help list and Data link). Not eyeballed in a browser by Claude.
- **Wrapup commit not yet in site assets:** `browse_stac.md` and the Downloads→Data wording in `download_gpkg.md` need `publish_site_assets.py`, and the new **?** href needs a console re-materialize (and the deploy the push triggers).

## Next step
1. When the wrapup commit's deploy succeeds: `AWS_PROFILE=atlas .venv/bin/python3 scripts/publish_site_assets.py`, then `.venv/bin/python3 scripts/submit_job.py --env prod grange materialize asset=console`.
2. Ask Scot whether grange looks right in a browser, then roll the console re-materialize to the other active atlases (`config_checks.ACTIVE_ATLASES`; use a bash loop script, not zsh `$CMD`).

## Open questions for Scot
1. **Rollout:** re-materialize `console` on all active atlases now, or let each pick it up at its next build?
2. **Internal console main panel (#290):** what should go there? Options in the issue.
3. **Catalog non-public listings (#289):** keep listing restricted layers, or publish public children only? Fold into #228?

## Decisions this session
- About This Atlas is a non-collapsible heading; only Help inside it collapses (one more level of toggle JS: `.sb-subtoggle`).
- Getting Started is for everyone (`audience: user`).
- Area download is built in the browser (no stored file); geometry is the bbox, not the original boundary.
- Help-topic lists removed from both admin and internal consoles.
- STAC Browser: self-hosted (no CORS change), build committed rather than built in CI, shared copy at `/local/stac/` (not per-atlas), shown on internal/admin only to start. Scot skipped a spike: additive, low risk.
- Non-public layers visible in the catalog by name/metadata: accepted for now (#289).
- Work directly on `main` for this kind of change.

## Issues filed / relevant
- #288 Published STAC catalogs have thin metadata for STAC Browser
- #289 Published STAC catalogs list non-public layers by name and metadata
- #290 Internal console main panel is empty since the help-topics list was removed
- Related: #228, #286, #323

## Gotchas
- `outlets` is replaced by a MagicMock in `sys.modules` by other tests; `test_atlas_area.py` loads the real file under a private name.
- STAC Browser v5 takes build settings as `SB_*` env vars; CLI flags were removed. `.gitignore` ignores `dist/`, hence `templates/stac_browser/`.
- `help_atlas.js` hides any paragraph whose code text is exactly `ATLASNAME`: keep "Put your atlas's ID in place of `ATLASNAME`." in its own paragraph.
- Local Playwright: Python module absent; STAC Browser's node_modules has it, and it needs `executablePath` to the cached `chromium-1223`.
- Push to main can be rejected by concurrent pushes (it happened); fetch, check overlap, rebase.

## Verify state on pickup
```bash
git log --oneline -3
curl -s -o /dev/null -w "%{http_code}\n" https://fireatlas.org/local/stac/
curl -s -o /dev/null -w "%{http_code}\n" https://fireatlas.org/local/documents/help/browse_stac.html   # 200 once site assets republished
gh run list --limit 1
aws --profile atlas s3 cp s3://scs-atlas-private-prod/grange/staging/outlets/console/admin/index.html - | grep -c "browse_stac.html"
```
