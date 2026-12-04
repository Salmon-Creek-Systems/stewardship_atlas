# Simplification review (2026-12-04)

The cloud migration is done (see [../architecture.md](../architecture.md)). The
system grew from small jobs on one box to a cloud system in steps, and each step
kept the previous one working. That was the right way to migrate, but it left
behind layers that existed only to bridge the steps. This review lists what
could now be simpler, in two parts:

- **A. Code:** what a `/simplify` pass would flag across the codebase: dead
  code, duplication, box-era assumptions, modules that do too much.
- **B. Architecture and dataflow:** consolidation now that every compute path
  is S3 + sessions, especially the question of making *everything* a job.

Nothing here is decided or started. Each item names what it costs today, the
change, and a rough size (S/M/L). The last section suggests an order, and
lists what Scot could relax to skip items.

---

## A. Code

### A1. Delete dead code and box-era leftovers · S

Nothing in production imports or runs these. Each one is a place a reader
(or Claude) can be misled.

| What | Evidence |
|---|---|
| `python/geopdf_generator.py` (303 lines) | No importers |
| `python/outlets_mapnik.py` (292) | Only a commented-out import in `outlets.py` |
| `python/json_config.py` | Only its own test imports it |
| `python/atlas_definitions.py` | Dagster UI entry that scans `SWALES_ROOT` on disk; runs nowhere |
| `python/docs/*.html` (524 KB), `documents/code/` (920 KB), `documents/html/` | Generated pdoc output, stale |
| `html` outlet (`outlet_html`) and `templates/console.html` (578 lines) | Retired 2026-10; still registered |
| `infrastructure/nginx/`, `infrastructure/systemd/`, `infrastructure/cron/` | The box's web server, worker service and crons |
| `infrastructure/api/handler.py` and the CDK stub-API branch | Phase 1 placeholder. A deploy without `api_image_tag` swaps prod's API for it: a trap, not a feature (make the tag required) |
| Box scripts: `start_app.sh`, `sync_atlas_local.sh`, `atlas_full_refresh.sh`, `new_atlas.sh`, `cutover_atlases.sh`, `submit_job.sh`, `serve_local.py`, `seed_atlas.py`/`atlas_seed.py` (one-time seed, done), `test_mapnik.py`, `test_qgis_pdf.py`, `test_sf.pdf` | Box or migration only |
| `configuration/`: the files of abandoned atlases (samuelsloop, wildwood, wvfd*, mather, laytonville, layt1, isf_920, cahto_creek_ranch, king_range_hike), the `*_layers.json`/`*_assets.json` pairs superseded by single-file GeoJSON, and `*~` editor backups | ~25 of 59 files |
| `documents/deployment/` | Box deploy runbooks |
| `KennedyDns`, `KennedySecurityGroup` stacks | Per-atlas box provisioning |

Nine of the 55 registered materializers are used by no active atlas
(`dst_match_simplified`, `federation`, `gdal_contours`, `html`,
`outlet_slides`, `terrain_rgb_tiff`, `terrain_rgb_tiles`, `url_raster`,
`webmap_private`). Some are waiting for future use (slides, federation), so
review these one by one rather than deleting them all.

### A2. Remove the htpasswd and `roles/` machinery · S

`atlas.add_htpasswds` and `setup_role_htpasswds` write `.htpasswd` files and
`{data_root}/roles/*.json` for nginx, which no longer exists. They shell out to
an `htpasswd` binary that isn't in the images (`os.system`, so it fails
silently). This code broke `/create` on Fargate this week (`e15f6b8`). Access is
Cognito groups now. Delete the code, and the default `admin`/`admin`
credentials text in the docs with it.

### A3. Fix the code that still reads the box's disk · S

- **Biochar:** `python/biochar_routes.py` reads
  `SWALES_ROOT/abi_demo/staging/layers/...` directly. That path doesn't exist on
  Lambda, so `/biochar_db` and `/landscape` raise. The routes also return 404
  on prod at every URL tried, so the abi_demo biochar page is probably broken
  on the cloud. These routes should use a read session like every other route.
- **Usage report:** `scripts/usage_report.py` reads its fixed-address
  exclusion list from `/etc/fireatlas/usage_exclude_ips`, which exists only on
  the box. On Fargate SCS's own fixed addresses are no longer excluded (the
  `fa_owner` cookie still works). The list could move to a private-bucket
  object or a secret.
- **Search for others:** `SWALES_ROOT`, `/root/` and `ATLAS_SHARED_DIR`
  defaults still appear in `atlas_create.py` and elsewhere. A grep-and-fix pass
  would find any more like this.

### A4. Split `outlets.py` and `eddies.py` by product · M

`outlets.py` is 3,275 lines and 47 functions: webmap, webedit, console,
sqlquery, sqldb, gpkg, STAC, the non-QGIS runbook and gazetteer, and the
templating they share. `eddies.py` is 2,506. The newer modules already follow a
better pattern: `outlets_game_kit.py`, `outlets_slides.py` and
`outlets_qgis_atlas.py`, one module per product, each registering its own
`asset_methods`. Moving each outlet into its own module the same way is
mechanical, it shortens the import path (A6), and it makes
`LAZY_MATERIALIZER_MODULES` the natural registry.

### A5. One registry for materializers and where they run · S–M

Three places must agree today:
- `asset_methods` in each module;
- `atlas.LAZY_MATERIALIZER_MODULES` for heavy modules;
- `runs_on: box` in the `shared_*.json` templates.

`tests/test_lazy_materializers.py` checks that they match. If each module
declared its own runtime (e.g. `RUNS_ON = 'worker'` next to `asset_methods`),
routing would follow the code and the JSON flags would go away. This also fixes
the name: rename `box` to `worker` in job targets and config.

### A6. Collapse the session helpers · S

`webapp.py` has `write_session`, `read_session` and `_config_session` over
`atlas_session.open_session`, which takes eleven keyword arguments (`wanted`,
`inputs`, `require_config`, `read_only`, `wait`, `ttl`, …), and
`atlas_job_runners._session` adds a fourth variant. Three named
constructors (`config_only`, `read(inputs)`, `write(inputs, wait)`) would cover
every caller. Mostly renaming, but it's the API every compute path uses.

### A7. One hydration strategy · M

The jobs Lambda hydrates declared inputs (`asset_inputs.py`, checked by
`scripts/check_declared_inputs.py`). The worker hydrates everything, because
"its workspace persists". On Fargate that's no longer true: each task starts
empty, so a cold worker downloads the whole atlas (~600 MB for scvfd) before
every first job. Using declared inputs everywhere gives one code path and
faster cold renders. Declared inputs that miss a file are already the
differential check's job.

### A8. Config: one representation, resolved one way · M–L

An atlas's config is `{atlas}/staging/atlas.geojson` merged with the four
`shared_*.json` files into `atlas_config.json`, a build artifact that must be
rebuilt after any source change (`config_only`). Known traps:
- top-level-only overrides, where a `config` block is silently discarded (#53);
- `access` defaulting to public, which fails open;
- `KeyError: 'fetch_type'` when the artifact is stale.

Two options:
1. **Resolve at read time:** sessions build the merged config on load, so
   there's no artifact to go stale.
2. **Keep the build, add a schema:** validate the source against a schema
   (missing `access` is an error; unknown keys are an error), so the
   overrides trap and the fail-open default can't happen.

Either way, step 4d (delete the repo copies of atlas configs) finishes the move
of config to S3. This is the one to discuss before doing; it touches #53.

### A9. Dagster: use it or replace it · M

Dagster runs in-process inside a session, only to order assets for
`refresh_layer` cascades (`atlas_dagster.py`, ~300 lines). It's a heavy
dependency in both images, and its UI and run history (its main features) run
nowhere. Two directions:
- **Replace** it with a ~50-line topological sort over the same asset graph.
- **Commit to it:** a real Dagster deployment, with the UI and schedules,
  which would also cover the hourly usage report and future recurring
  refreshes.

CLAUDE.md asks to preserve the uniform `asset_methods` pattern for Dagster.
Either option keeps that pattern; only the executor changes.

### A10. Naming that encodes history · S, but wide

- **`swale` / `swalename`:** these mean *atlas* in the API, routes and
  templates.
- **`box`:** names the render queue and worker target.
- **`data_root` and `SWALES_ROOT`:** name what is now a session workspace.
- **`versioning.atlas_path(version='app')`:** still exists for the old `app/`
  checkout symlink.

Renaming is cheap with tests, but it touches URLs, so do it alongside other
API changes (B1, B5) rather than on its own.

### A11. Run the tests in CI · S, highest value per hour

`deploy-cloud.yml` deploys without running `python/tests` (84 test files),
and the local environment can't import most of the code. The API image has
every dependency the tests need, so one step that runs pytest inside the built
image before pushing would catch regressions like the htpasswd one before they
reach a deploy.

---

## B. Architecture and dataflow

### B1. Make every mutation a job · M–L, the big one

Today there are two kinds of write:

- **Jobs:** 8 kinds. Each has a status record in S3, progress lines, a
  retry path, a dead-letter queue, and a place in the console.
- **In-request writes:** about 16 routes do their work inside the API call:
  `delta_upload`, `move_features`, `store`, `comment`, the sheet
  import/export, `clear_layer`, `copy_layer`, `save_config`,
  `set-current-version`, `reset-staging`, both photo ingests, and the SQL
  routes. They have no record, no progress, no retry, and the 60 s API
  timeout is a hard wall. #250 (SQL timeouts on big atlases) is this wall,
  and so was the email ingest timeout fixed in `72dcfb4`.

**Proposal:** every route that changes an atlas submits a job, and the API only
validates, authorizes, enqueues and reads status. The pieces already exist:
- `atlas_jobs` (records, queues, routing);
- `atlas_job_consumer` (both consumers);
- the console's polling code.

**Payoffs:**
- **Visibility:** one place, `{atlas}/jobs/`, holds every change with its
  author, inputs and outcome. That's an audit log for free, and it answers
  "what changed this layer?". It also covers most of #247, the missing
  request logging.
- **Extensibility:** a new capability is a runner plus a route, with no new
  infrastructure. Federation pulls, scheduled refreshes and email
  bounce-backs all fit.
- **Simpler API:** the API Lambda no longer needs GDAL, DuckDB or geopandas,
  only validation and S3/SQS. It gets small, starts fast, and could drop to
  a zip Lambda, which removes the cold-start work in CLAUDE.md (2,082 → 1,093
  modules).
- **No timeout wall:** a slow job just takes longer.
- **One lock discipline:** every writer is a consumer, so the lease lock
  (`atlas_lock`) arbitrates between consumers, never between a request and a
  job.

**Costs:**
- **Latency:** a webedit save becomes enqueue, then a consumer run, then a
  poll: ~1–3 s on a warm Lambda instead of a single response. Mitigations:
  `delta_upload` can stay synchronous for *writing the delta* (cheap, append
  only) and make *applying it* the job, which matches the data model (deltas
  are pending inputs, refresh is the only mutation; see
  [../data_architecture.md](../data_architecture.md)).
- **UI work:** every page that calls these routes needs the submit-and-poll
  pattern. Only the console has it now.

A middle path is to move only the slow or risky routes (SQL, sheet
import/export, photo ingests, `reset-staging`, `copy_layer`) and leave the
small edits in the request.

### B2. Email and photos come in as jobs · S–M

The email Lambda parses mail, then makes an HTTPS call back through CloudFront
to the API with a service token, and the API opens a session. That's three
hops, a secret, and the API timeout. Instead, the email Lambda (or an S3
event on `atlas-ingress`) could write a job record and enqueue an `ingest_photo`
job directly. The service token, the origin hop and
`IMAGE_BY_REFERENCE` staging all go away. Same for `/ingest/web_photo`. Builds
on B1.

### B3. One serving representation for published versions · M

A publish now writes:
1. the STAC catalog;
2. archived layer and outlet objects, split across both buckets by access;
3. a full serving copy at `{atlas}/{version}/`;
4. another full copy at `{atlas}/current/`;
5. the `current.json` pointer.

That's three copies of every public file, plus the stale-key pruning that
keeps `current/` a mirror. Serving `current/` through a pointer (a CloudFront
KeyValueStore entry, read by the viewer-request function and rewritten to
`{version}/`) removes one copy and the pruning, and makes "set current
version" an instant pointer flip. CLAUDE.md records this as a possible later
change; it fits now that publish is catalog-driven.

### B4. Fewer buckets · M

There are seven buckets from three eras:
- **Per env:** `scs-atlas-private-{env}`, `scs-atlas-outlets-{env}`,
  `scs-atlas-logs-{env}`.
- **Older:** `scs-atlas-data` (photos, COGs), `atlas-ingress` (mail),
  `scs-internal` (the default source bucket in `atlas.add_layer`; it's
  public-read, so a hazard for anything uploaded there).

Photos and COGs could live under `{atlas}/media/` and `{atlas}/rasters/` in the
outlets bucket (per env, behind the same CloudFront). That removes a
separate CORS setup and public-read policy, and gives staging its own media. Mail could be a prefix of the private bucket. A side benefit:
`scs-atlas-data` has **no versioning**, unlike the private and outlets
buckets, so a deleted field photo can't be recovered today. (Turning on
versioning there is a one-line fix worth doing on its own.) This needs a
migration of existing photo URLs, which are stored on features, so it's
worth doing only when that data is touched anyway.

### B5. Clean up the API surface · S–M

- **GET routes that change data:** `clear_layer`, `copy_layer`,
  `add_layer` (GET), `refresh`, `refresh_layer`, `materialize_asset`,
  `publish`, `reset-staging` and `set-current-version` all change data on
  GET. The ID-token cookie is `SameSite=Lax`, which is sent on top-level
  cross-site navigations. A link or redirect that a logged-in admin follows
  could clear a layer or reset staging. This is a security fix worth doing on
  its own, before any wider rework: make them POST and check `Origin`.
- **Prefixes:** the biochar router's `/api/biochar` prefix under an API
  already mounted at `/api` (A3) suggests the same check is due for every
  router.
- **With B1:** most routes become "submit job kind X", so a single
  `POST /jobs {kind, atlas, params}` with per-kind role checks could replace
  many of them.

### B6. Visibility: one place to see what happened · S–M

Today the record of a change is spread out: job records (jobs only),
CloudWatch for four functions and one ECS service, `config_changes.log`,
delta provenance, and nothing for in-request writes. With B1 the job record is
the one place. On top of that:
- a small console page (or the existing technical console) listing recent
  jobs across atlases;
- a CloudWatch alarm on each dead-letter queue (none exists; a failed job
  is noticed only by whoever submitted it);
- structured request logs (#247).

### B7. Worker shapes, later · M

There's one worker size (4 vCPU / 16 GB, ~$0.23/h). Most renders need far
less. Once job records carry duration and peak memory (cheap to add), splitting
into a small and a large worker task definition, or routing small heavy-image
jobs to the Lambda's 10 GB container instead, becomes a data-driven choice.
Not worth doing until costs show up in the bill.

### B8. Customer-account deploys · M, when needed

Everything is in one CDK app keyed by `env_name`, which is most of the way to
"deploy into a customer's account":
- **Account-specific values:** a few values are hard-wired to this account:
  `scs-atlas-data`, the account id in docs, the Route 53 split across a
  second (personal) account, and `scs-internal`.
- **Images:** they're built per env in CI.

Collecting those values into one per-deployment settings object (domain,
buckets, IdP, image registry) would make a customer deploy a configuration
rather than a fork. B4 makes this much easier.

---

## Suggested order

| # | Item | Size | Why this order |
|---|---|---|---|
| 1 | A11 tests in CI | S | Makes every later change safer |
| 2 | B5 (GET → POST for writes) | S | Security; independent of everything else |
| 3 | A3 box-disk reads (biochar) | S | A live breakage |
| 4 | A1, A2 dead code, htpasswd | S | Pure deletion; the "big cleanup" Scot planned |
| 5 | A7 one hydration strategy | M | Faster cold renders; one path |
| 6 | B1 every mutation is a job (start with SQL, sheets, photos) | M–L | Fixes #250's wall, gives the audit trail; B2 and B6 build on it |
| 7 | A5, A6, A10 registry, sessions, naming | S–M | Easier once B1 settles the API shape |
| 8 | A8 config | M–L | Needs a design discussion (#53) |
| 9 | A4 split outlets/eddies | M | Mechanical; do it when touching those files |
| 10 | B3, B4, A9, B7, B8 | M each | When there's a reason |

### If Scot relaxed X, skip Y

- **If a webedit save may take 2–3 s instead of ~1 s:** B1 can include
  `delta_upload` and the API needs no geo libraries at all. Otherwise keep
  delta *writes* synchronous and move only the *apply*.
- **If stored photo URLs can change** (or old ones can redirect): B4 becomes
  simple. Otherwise photos stay in `scs-atlas-data`.
- **If Dagster's UI isn't wanted in the next year:** A9 is a deletion.
  Otherwise it's a deployment project.
- **If config stays a build artifact:** A8 is only a schema check (M), not a
  redesign (L).
- **If no customer-account deploy is planned this year:** skip B8.
