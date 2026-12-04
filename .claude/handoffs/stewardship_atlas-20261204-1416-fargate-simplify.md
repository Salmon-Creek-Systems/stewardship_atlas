# Handoff: stewardship_atlas-20261204-1416-fargate-simplify

- Repo / branch / HEAD: stewardship_atlas, `feature/cloud-phase3-compute` (worktree `sa_cloud`), docs at `92247bc` plus this wrapup commit; pushed to branch and `main`. Untracked: `infrastructure/lambda_build/` (gitignored-style build dir, expected).
- Session: 2026-12-04, Phase 5b (Fargate render worker) finished on staging and prod; simplification review; docs brought up to date.

## Where things stand
- **Phase 5b done.** Render worker is ECS Fargate scaled to zero on staging and prod (`render_worker.py`, `cfb7a4b`, `b96980c`). Verified: SFE runbook (45 s staging / 48 s prod), kennedy DEM, scvfd game_kit, usage ECS task, `/create` from cold (~4:49), scale-to-zero.
- **The box** no longer runs workers or the usage cron (stopped/disabled). It still has certbot cron, postfix, SSH. **Don't stop it without asking** — Scot keeps it as a general Unix box for now.
- **Docs:** new `documents/architecture.md` (as-built, diagrams) and `documents/development/simplification_review.md` (A1–A11 code, B1–B8 architecture, suggested order). CLAUDE.md, developers_guide, data/technical architecture docs updated (`92247bc`).
- Nothing from the simplification review is started; Scot asked for no changes.

## Next step
Scot picks. My recommendation: #249 (Anthropic secret), then #252 (P1: data-changing routes accept GET, CSRF with SameSite=lax), then #259 (SES rule drift — a CDK deploy could drop 28 atlases' email).

## Open questions for Scot
1. **Simplification review** — which items, in what order? (`documents/development/simplification_review.md` "Suggested order")
2. **The box** — stop/delete, and when? (Phase 6b)
3. **Staging cleanup** — delete `fargatetest1` and `racetest-*` atlases on staging? (list objects first)
4. **bsfd** — add to `ACTIVE_ATLASES` (gets Cognito groups on next deploy), or wait for #261?

## Decisions this session
- Service ARN built from fixed names to break the CloudFormation cycle (API → service → taskdef → distribution → API).
- `WORKER_ENVS="staging prod"` in CI.
- Earlier (2026-12): no warm worker — costs more than the box (Scot).
- Email ingest-as-job is folded into review item B2, not a separate issue; `cutover_atlases.sh` not fixed (slated for deletion in the review).

## Issues filed / relevant
- #252 data-changing routes accept GET (P1, security) · #253 biochar routes 404 / read box disk · #254 usage report lost fixed-IP exclusion · #255 version `scs-atlas-data` · #256 real sender email in developers_guide example (needs a human edit; privacy hook blocks Claude)
- #257 orphaned webedit pages · #258 raw NoSuchKey XML · #259 SES rule drift · #260 remove next.fireatlas.org · #261 /create atlases lack Cognito groups · #262 user-admin page · #263 port kennedy e2e · #264 tests in CI
- Commented on #242: kennedy runbook renders 0 pages (bbox-only region).
- Not filed: kennedy `lidar_basemap.tiff` missing everywhere, so `hillshade_tiles` fails (data gap).
- Already tracked: #34 Overture pin, #167 /create reports success when inlets fail, #249, #250.

## Gotchas
- Worker task starts with empty `/tmp`; code assuming box dirs must `mkdir` (`e15f6b8`).
- `scripts/submit_job.py` needs `.venv/bin/python3` (boto3).
- zsh doesn't word-split `$P`; export `AWS_PROFILE`/`AWS_REGION` instead.
- The privacy hook blocks Bash edits of files containing sender emails; use Edit and leave those lines alone.

## Verify state on pickup
- `git log -1 --oneline origin/main` (the wrapup commit)
- `aws ecs describe-services --cluster atlas-prod --services atlas-worker-prod --profile atlas --region us-east-1 --query 'services[0].desiredCount'` → 0 when idle
- `curl -s -o /dev/null -w '%{http_code}\n' https://fireatlas.org/api/me` → 401
- `gh issue list --search "252..264" --state open`
