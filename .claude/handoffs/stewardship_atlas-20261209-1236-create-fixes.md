# Handoff: stewardship_atlas-20261209-1236-create-fixes

- Repo / branch / HEAD: stewardship_atlas / `main` / `f004264` plus this wrapup commit, pushed. `fix/slash-redirect-create` is fully merged and pushed (it can be deleted).
- Uncommitted and not from this session (leave alone): `python/tests/test_easement_traverse.py`, `documents/development/survey-ingest.md`, `scripts/easement_986_236/extended/`.
- Session: 2026-12-05 to 12-09. Evacuation Game on the cloud, then overlook's map preview on kennedy, then a run of /create bugs found while creating `sfm`.

## Where things stand
- **Evacuation Game:** scvfd `game_kit` renders on the staging Fargate worker with no code change, and the results match the box exactly. Prod's scvfd board is still the 12-01 seed and hasn't been re-rendered. Paused by Scot.
- **Overlook:** kennedy's **staging-env** config has `map_view` (bbox center, z10, USGS, roads+creeks), and its overlook page has the preview. **Prod hasn't been touched.** It needs the same config push, a materialize, and a publish.
- **sfm:** created on prod with the simple starter. iNaturalist (197) and parcels (Mendocino OA, 176) were added by hand, plus `show_user_location` and `cloud.outlets`. Scot published it.
- **Live on prod** (`f004264`, verified with curl and the Lambda image tag):
  - slashless directory URLs → 301 to the slashed form (`viewer_request.js` rule 8)
  - console role links end in `/`
  - `/create_atlas` wakes the worker through `webapp._submit` (#268, cause 1)
  - `/create` Go to field (#270, closed)
  - site assets republished
- **Not live everywhere:** the console link fix reaches each atlas only on its next console materialize. The staging env still runs the 12-08 code (#271).

## Next step
Scot wanted to talk about **overlook layout and design**. Start by asking his answers to:
1. **How to view it:** screenshots of the staging page through Claude in Chrome (he'd need to be logged in), or a local render.
2. **Scope:** overlook only, or a look for every page.

Then mock up options as private artifacts before editing `templates/overlook.html`.

## Open questions for Scot
1. **Overlook zoom:** z10 makes kennedy (~2 km) a speck. Use 13–14? Then do the prod push, materialize and publish.
2. **Overlook default view:** make "bbox center, z10, USGS, roads+creeks" the code default when `map_view` is unset (`overlook.preview_map`)? Deferred; it changes kennedy's current fallback.
3. **game_kit on prod:** re-render scvfd's board on prod (`submit_job.py --env prod scvfd materialize asset=game_kit target=box`)?
4. **Evacuation Game (from 11-09):** rebuild guard before replay? Does Scot want to write the replay ID matching? Tighten-and-log vs fail for #228?
5. **sfm:** add it to `ACTIVE_ATLASES`?

## Decisions this session
- Design work stays in Claude Code, not the Claude design app (Claude's recommendation; Scot went along).
- #268 was raised to P0 and expanded instead of filing a duplicate. Its backstop-alarm half is deferred: it needs an EventBridge schedule plus IAM.
- The slash fix went to prod without a staging pass. A branch can't deploy staging, and Scot approved merging.
- `/create` Go to reuses `shared_utils.js` (now a site asset), not a second parser.

## Issues filed / relevant
- #268 P0 `/create` never starts the worker. Cause 1 fixed; cause 2 (dead backstop alarm) and the "config fails check" defect remain.
- #269 `/create`: show progress at once, and a readable message on a 401.
- #270 `/create` Go to (closed).
- #271 staging drifts behind prod, and there's no pre-prod path (new at wrapup).
- #264 tests in CI (comment: the webapp tests need Python 3.10+).
- #261 `/create` atlases lack Cognito groups. #259 the SES receipt rule vs CDK. #249 the Anthropic key secret is missing on prod.

## Gotchas
- **Staging lags prod:** redeploy it (`gh workflow run deploy-cloud.yml --ref main -f env_name=staging`) before testing anything new there.
- **Webapp tests won't import on the laptop** (Python 3.9). Run them from a scratch copy on the box (`ubuntu@`, Python 3.10), then delete the copy.
- **`atlas_config.py` defaults to the prod bucket.** Set `ATLAS_PRIVATE_BUCKET=scs-atlas-private-staging` to target staging.
- **`/create` configs fail `atlas_config.py check`** (no `show_user_location`, no `cloud.outlets`). Add both before any push.
- **CloudFront logs lag several minutes.** A missing request may just not be delivered yet.

## Verify state on pickup
```bash
git log -1 --oneline origin/main
curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n" https://fireatlas.org/kennedy/current/outlets/webmap   # 301 → .../webmap/
aws lambda get-function --function-name AtlasCloud-prod-ApiFunctionCE271BD4-K0BRD7S9wAeZ --profile atlas --region us-east-1 --query Code.ImageUri --output text   # :f004264…
gh issue view 268 --json state,title
```
