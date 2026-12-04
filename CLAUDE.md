# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Stewardship Atlas

A geospatial data management system for creating and maintaining fire safety atlases. Each atlas serves a different customer (fire departments, fire safe councils) with customized layers, styling, and outputs.

## Quick Links to Documentation

- **Developer's Guide**: `documents/developers_guide.md` - Configuration, layers, assets, Jupyter workflows
- **Technical Architecture**: `documents/atlas_technical_architecture.md` - Core concepts and implementation details
- **Data Architecture**: `documents/data_architecture.md` - Conceptual model: layers, assets, deltas, refresh, versions
- **Data Interaction Guide**: `documents/data_interaction_guide.md` - All the ways to view/edit data
- **QGIS Outlets**: `documents/qgis_outlets.md` - PDF generation with QGIS
- **Roadmap**: `documents/roadmap.md` - Strategic project roadmap
- **Cloud-Native Plan**: `documents/cloud_native_plan.md` - Phased migration to S3/CloudFront + Lambda; Phase 1 done
- **CDK Runbook**: `infrastructure/cdk/README.md` - Stacks, toolchain, first-deploy steps
- **Federation v2 Design**: `documents/development/federation_v2_design.md` - Post-cloud, one layer with many sources; design only (#224)

## Decisions & Constraints (2026-10)

- **The old `html` console is retired.** Every atlas builds `console`; starters, `/create`, full builds and `atlas_full_refresh.sh` materialize it instead. nginx 301-redirects `…/outlets/html/…` → `…/outlets/console/…` (old bookmarks, QR codes, printed runbooks) and gates `console/(admin|internal)` with the same htpasswd files the html console used. The stale `html/` dirs stay on disk until the cloud cutover — don't delete them, don't link to them. Home links go to `../console/public/` (incl. webedit, for now).
- **`versioned_outlets` must stay `[]`** on every atlas. It is a publish *copy filter* (#131 C9); the old `["html", "webmap"]` would drop the console from every version and the S3 push. `tests/test_json_configs.py::test_active_atlas_configs_are_current` enforces it.
- **Active atlases** (kept current; listed in that test): scvfd, kennedy, westport, fhe, gilhamhike, king_range, napachar, south_fork_eel, abi_demo, mineralkinsey, nfsc_refugia, angelo, sherwood_ranch (13; `config_checks.ACTIVE_ATLASES` is the list the code uses). **Abandoned — don't update or migrate:** samuelsloop, layt1, king_range_hike, wildwood, ft*, south_fork_eel_2026_10_02, the box's backup/test dirs, and (dropped 2026-11-19) mather, isf_920, laytonville, cahto_creek_ranch. All active atlases are single-file `configuration/{atlas}.geojson`, have `show_user_location` on every webmap, and a `cloud.outlets` allowlist.
- **`/create` writes `configuration/{slug}.geojson`** in the shared checkout (not `staging/atlas.geojson`), because every console layer action and `atlas_full_refresh.sh` read the source from there. Still uncommitted on the box like other console edits (#195). On older `/create` atlases, `staging/atlas.geojson` is a stale birth copy — the repo file is the source.
- **Help pages:** every `documents/help/*.md` starts `# Title` then `<!-- audience: user|admin|developer -->` (`python/help_docs.py`). The manuals (`user_manual.md`, `admin_manual.md`) are short narrative that links to help pages instead of repeating them; `user_guide.md` is now `developers_guide.md`. In-app `?` links open the most specific page in a new tab (`/local/documents/help/{page}.html` or a manual `#section`). `tests/test_help_docs.py` fails on a missing tag, an unlinked page, or any `?` whose target or anchor doesn't exist — add the page and a manual link together.
- **Customer-facing copy uses US spelling.**
- **Federation v2 is design only and post-cloud (#224).** No branch or code until Scot says to start, and don't design for the box. Federated features are read-only to the consumer and consumer-side changes are out of v2, because a real answer needs the delta rethink (#223). Don't add anything just to prohibit chains; they're expected eventually. All share changes wait for the source's next publish, which keeps the data flow simple. `documents/federation-overview.md` still describes v1.
- **Evacuation Game (`game_kit`) runs on any atlas, using only what the atlas has.** The atlas bbox is the game world: don't add data, connect roads across the crop, or add a connector step. A road reaching the edge is an exit there, and each clipped piece is judged on its own network. One main-network exit is a real finding the readiness page calls out, not a bug; admins edit `safe_locations` if they disagree.
- **An outlet's access is the most restrictive of its own and its inputs' (#228).** Scot's rule; not implemented yet. Today only `console/(admin|internal)` is gated, so a `game_kit` declared admin still loads without a login.
- **Don't roll the `overture_roads` touch-the-atlas query (`ab53843`) out to atlases with hand-edited roads** (scvfd, kennedy, gilhamhike) until rebuild replays deltas (#200, #223). The rollout path is `config_only` + rebuild, and a rebuild drops those edits.
- **Atlas tours don't live in this repo.** A tour (an overview walkthrough of one atlas, with preset map-view links) is a markdown file in `Salmon-Creek-Systems.github.io/_tours/`, auto-listed at salmoncreeksystems.com/tours/. Chosen over a fireatlas.org render step because it reuses Jekyll and existing styling and doesn't add to the box being retired. Tour links point at `staging/` deliberately; CURRENT may be stale, so revisit them during the cloud migration. Don't put tours in `documents/release_notes/`. The tour page frames each map link as a small live map (`assets/js/tour-maps.js` there) by adding `&embed=1`, which `webmap.js` and `3dview.py` read to hide their panels and turn on cooperative gestures; an atlas shows the full UI in the frame until its webmap and 3dview are re-materialized.
- **Slides come from a tour (`slides` outlet, 2026-11).**
  - **What it renders:** `"tour": "<name>"` reads `_tours/<name>.md` from GitHub `main`. Each `[text](…/outlets/…)` link is a slide: the link text is the title, and the paragraph it sits in (else the previous one) is the notes.
  - **What it writes:** `NN_slug.png`, `slides.json`, a remark.js `index.html` (console tokens; fireatlas.org dark panel on the title slide) and, with `gslides: true`, one Google Slides deck per outlet.
    - The deck's id is in `gslides.json`, and re-runs rebuild that same deck, overwriting edits made in Google Slides.
    - It's shared with `admin_emails` as writers plus anyone with the link (the gspread service account, `scs-scvfd` project; Slides API enabled 2026-11-14).
  - **Rendering:** headless Chromium with `?chrome=0`, waiting for `window.atlasMapReady`. A 3D view can take ~130 s on software WebGL, so the 3D wait is 240 s.
  - **Animated routes:** the bare view skips route playback, so a route (`p`) view renders its opening camera position.
  - **How to run it:** not from `/refresh` yet (async endpoint vs `sync_playwright`, #231). Use `scripts/tour_slides.py <atlas> <tour> --gslides` on the box. A tour edit only shows after a full re-render; `--deck-only` reuses old PNGs.
- **3D views must list `in_layers`** (#232). Without it every layer is draped, admin ones included, and SFE loaded ~35 MB. `visible_layers` picks which start on; any linestring in it is offered in Animate Camera. Done for scvfd and SFE only.
- **Smoothed camera routes (`camera_route_smooth` eddy, 2026-11).** `in_layer` linestring → `{in}_smoothed` (`python/camera_route.py`): corners over `min_turn_deg` (30) rounded, densified to `spacing_m`, and per-vertex `camera_lift_m` from a `max_grade` climb envelope over Terrarium ground. Lift is stored *relative to* the Height slider (camera = slider + lift + lag), because Scot wants the slider to keep working. Reference: scvfd `miranda_to_kennedy_smoothed`. Re-run the eddy after editing the source line. Camera marks / look points are designed in #240, not built — keep it small ("not animation software").
- **Legend rows target the geometry layer for lines and polygons** (`map_style.legend_target_id`), the label layer for points. "Only rendered" queries the target id, so a label target hid lines whose labels hadn't drawn. Every page that adds `MaplibreLegendControl` must call `installLayerGroupVisibility(map)` (`templates/js/shared_utils.js`) first, so a row toggles its whole `metadata.group`; `tests/test_legend_group_visibility.py` enforces it. Other atlases pick this up on their next webmap/webedit materialize (#230). `scripts/legend_probe.py` checks a page headlessly on the box.
- **3D sky is a CSS gradient behind `#map`.** MapLibre 4.7 draws nothing above the horizon. A real `sky` needs MapLibre 5.
- **`s3_map_polygons` traces colored outlines off a GeoPDF/GeoTIFF** (`map_trace.py`; scvfd `thp_boundaries`). It reads PDFs with system `osgeo.gdal` because rasterio's bundled GDAL has no PDF driver. Re-running it, like any s3 inlet, appends duplicates (#190).
- **scvfd `federated` is a static copy** of the kennedy and mineralkinsey atlas boundaries (an s3_geojson inlet), not federation; it won't follow boundary changes.
- **scvfd `easement_986_236` and `thp_haul_route` are static s3_geojson imports (2026-11-20),** admin-only and shown only in `private_webmap`. Scot accepted that "admin" is still world-readable on the box (#144) because every input is public record. They come from `scripts/easement_986_236/`, a deliberately ungeneralized record of one analysis: copy and edit it for the next easement, and generalize only then. Its README holds the method and the caveats that must travel with the result. The main caveat: the deed line is shifted ~60 ft to fit the county road on courses 1–8.
- **`regions` is an ordinary starter layer; `atlas.create()` writes no layer data (2026-11-21, #188).** create() used to seed `regions.geojson` with the atlas bbox, and that overwrote hand-drawn regions on every full build. Scot chose to delete the special case instead of guarding it, so other ways to seed regions stay possible. New atlases start with regions empty (`refresh_all_vector_layers`), and `/create` uploads still arrive as `create` deltas. The atlas extent lives only in `dataswale.bbox`. Leftover bbox regions are #242. Don't remove one with webedit Delete: it intersects, so it takes every region inside too (#241).
- **No poppler locally, and no Homebrew.** `scripts/pdf_tools/*.swift` reads PDFs with macOS PDFKit: text, page renders, crops and contact sheets. Run them as `swift scripts/pdf_tools/pdftext.swift FILE FIRST LAST`. The Read tool can't render PDFs past 10 pages without them.

## Cloud Migration Decisions (branch `feature/cloud-phase3-compute`, 2026-11)

The full record is in `documents/cloud_native_plan.md` (Phase 4). These are the constraints to know before touching the code:

- **One cutover for Phases 3+4, 13 atlases** (`config_checks.ACTIVE_ATLASES`). The branch stays open until then. Merging it to main *is* the cutover: the box pulls main, and CI deploys the prod API.
- **Every "started, poll it" endpoint is a job** (`atlas_jobs`): publish, `/refresh`, `/materialize_asset`, `/refresh_layer`, add/edit/delete layer. Reason: on Lambda a FastAPI background task never runs. Status lives in S3 at `{atlas}/jobs/{id}.json`, and `/job-status` returns it. Don't add `BackgroundTasks` or in-memory status dicts.
- **The render worker is ECS Fargate, scaled to zero (Phase 5b, 2026-12-04), not the box.** `runs_on: box` keeps its name but now means the `atlas-render-{env}` queue, consumed by service `atlas-worker-{env}` in cluster `atlas-{env}` (`infrastructure/cdk/render_worker.py`; image `infrastructure/worker/Dockerfile`, built by CI for each env in `WORKER_ENVS`). Queueing a job wakes it; it scales itself to 0 after 10 idle minutes; a queue alarm is the backstop. Cold start ~1.5 min. Scot rejected a warm worker because it would cost more than the box. A worker task starts with an empty `/tmp`, so code that assumed a box directory existed (e.g. `{data_root}/roles`) must create it. Logs: the `AtlasCloud-{env}-RenderWorkerLogs…` log group. `scripts/submit_job.py` needs the repo `.venv` (boto3).
- **`runs_on: box`** on an asset or template sends its jobs to the render worker; everything else runs on Lambda. Anything that needs QGIS, Chromium or a function that imports `osgeo` must be `runs_on: box`; `tests/test_lazy_materializers.py` enforces it. New box-only materializer modules go in `atlas.LAZY_MATERIALIZER_MODULES`, not in eager imports.
- **Keep heavy imports out of webapp's import path** (geopandas, pandas, matplotlib, networkx, rasterio, eddies). The API Lambda's cold start is mostly module loading: 2,082 → 1,093 modules took it from 5–8 s to 3–4 s.
- **Access (task 6):** one private tier per atlas for data (`admin` aliases `internal`, retired organically); roles are capabilities checked by the API. Don't merge the consoles before cutover.
- **Auth (task 6, `atlas_auth.py`, `webapp_auth.py`):**
  - **The API never returns 403.** The distribution turns every 403 into the login page, so auth failures are 401 with `error: login_required|forbidden`.
  - **A new route is admin-only** until it's listed in `atlas_auth.ROUTE_ROLES`.
  - **`scs-admin` is admin on every atlas** (Scot's default unless he says otherwise); an SCS account needs no per-atlas groups.
  - **Webedit always requires a login.** Don't make `delta_upload` or other editing routes public.
  - **Sessions last 1 day,** Cognito's ID-token cap.
  - **Tests run with `ATLAS_AUTH=off`** (`tests/conftest.py`).
  - **Live and verified on staging (2026-11-25).** `scripts/cognito_login.sh USER PASS` logs a password user in from the shell for curl checks. Scot uses Google sign-in, not a password account.
  - **Changing a Cognito IdP secret needs `update-identity-provider`;** a redeploy doesn't re-read a dynamic reference (`infrastructure/cdk/README.md`).
- **Staging CDK deploys need** `-c env_name=staging -c atlas_domain= -c certificate_arn=`; without them staging tries to claim `next.fireatlas.org`. CI adds them for non-prod.
- **The OIDC trust temporarily includes this branch** (staging deploys only). Revert at cutover (#236).
- **Staging is login-only.** `/*/staging/*` is served from the private bucket behind signed cookies, so anonymous visitors get the login page. Reason: staging is unpublished work in progress. Old QR codes that point at `staging/` will land on the login page until cutover, and Scot has accepted that.
- **Every published version is served at `{atlas}/{version}/`** as well as at `current/` (`atlas_store.serve_version_copy`). Reason: Scot wants older data to stay browsable; versions can be archived later if S3 grows. Box versions are not backfilled. A version name in `atlas_store.RESERVED_ATLAS_SEGMENTS` is refused before anything is written. `current/` stays a copy, not a pointer; a KeyValueStore pointer is a possible later change.
- **Link rule for feature links.**
  - **Stored links:** the stored `webmap_url` points at `{base_url}/current/outlets/webmap/?…` (`map_style.webmap_view_url`).
  - **Page links:** pages link relatively, written at materialize time (`map_style.page_view_href`), so a version's runbook index and Regions dropdown stay inside that version.
  - **No rewriting:** Scot rejected rewriting URLs in the browser and rewriting them at publish. Don't propose either again.
  - **Exceptions:** exports (GeoPackage, sqldb, layer downloads) still point at `current/` (#246). The webmap QR code points at `current/`.
- **`app_url` is `/api` on every atlas,** so pages call the API on their own origin (`config_checks.API_PATH`). The config check refuses anything else, which means `atlas_config.py push` can't send a box address to S3.
- **The CloudFront viewer function took over nginx's URL rules** (`infrastructure/cdk/functions/viewer_request.js`; node tests in `viewer_request.test.mjs`).
  - **What it covers:** old `{atlas}.fireatlas.org` hosts, `/identify_as_scs`, the landing page, bare `/{atlas}`, `CURRENT`→`current`, `html`→`console`, and directory index pages.
  - **New paths:** a new top-level path that isn't an atlas must be added to its `RESERVED` list.
  - **Function name:** it keeps the name `atlas-directory-index-{env}` so CloudFormation updates it in place.
  - **Also:** `/create` → `local/create/index.html`, `/usage` → `/api/usage/index.html`. Node tests: `node --test infrastructure/cdk/functions/*.test.mjs` (a bare directory argument doesn't work).
- **The API must never redirect** (`redirect_slashes=False`; don't add routes ending in `/`). Behind the function URL a request's trailing slash arrives stripped, and any redirect the app builds is absolute to the function URL's own host, which strands the browser on `not_via_cloudfront`. Found via `/usage` on staging, 2026-11-28.
- **`/create` is a `create_atlas` job, always on the box** (`python/atlas_create.py`).
  - **Request vs job:** the request does the quick checks; the runner re-checks that the name is free, because two creates seconds apart both pass the request's check.
  - **Uploads:** an uploaded boundary is stored beside the job at `{slug}/jobs/{id}.boundary.geojson`.
  - **The page:** a site asset (`local/create/index.html`) that calls `/api` and polls `/job-status`.
  - **SES:** the address is registered only when `ATLAS_ENV=prod` and the creator is logged in. This is the gate for anonymous creates, which Scot may allow later.
  - **`port: 9000`:** stays in new atlases only because `build_atlas_from_geojson` requires the key.
- **Job runners are `(job, report)`.** `report(message)` appends to the job status's `progress`, and a rerun resets it. Every runner takes it; only create reports so far.
- **Email Lambda is ready for cutover but still posts to the box.**
  - **Token:** it reads `x-atlas-service-token` from `atlas/service-token-{env}` at runtime.
  - **Large photos:** with `IMAGE_BY_REFERENCE=1`, it stages the photo in `atlas-ingress/images/` (not the watched `incoming/`) and sends the key, because a function URL takes at most 6 MB. `/ingest/email_photo` reads only `images/{email}/{file}`.
  - **At cutover:** in `infrastructure/cdk/app.py`, set `webapp_url` to the prod distribution's `/api` and `image_by_reference=True`.
  - **Rehearsing:** `scripts/rehearse_email_photo.py` runs the handler locally against any API, with no SES.
- **Log-in/log-out link: console only** (Scot, 2026-11-28; not the webmap). `/local/js/auth_link.js` fills `<a data-auth-link>` from `/api/me`. **The console outlet renders `templates/console_new.html`;** `console.html` is the retired html console's template. Edit the former.
- **Usage report after cutover** (`usage_report.py --source cloudfront`), run hourly at minute 27 as an ECS scheduled task from the worker image (the box cron `infrastructure/cron/fireatlas-usage-cloud` is retired).
  - **Raw logs:** CloudFront logs go to `scs-atlas-logs-{env}`, cookies included, and expire after 30 days (Scot) because they hold session and signed cookies.
  - **Cleaned logs:** they keep only `fa_owner` and live under `usage/logs/` in the private bucket for 400 days.
  - **Serving:** the report is served at `/api/usage/` for `scs-admin`.
- **The render worker needs `HOME`** (the worker image sets `HOME=/root`); without it every DuckDB inlet fails. **Overpass refuses generic User-Agents** (406), so `fetch_osm` sends `stewardship-atlas/1.0`. Both fixes reach prod with the cutover; Scot chose to wait, and the plan doc's cutover sequence has the checks.
- **`/files` and `/create-status` are retired** (#244). `tests/test_retired_routes.py` keeps them gone.
- **Staging jobs without a login:** `scripts/submit_job.py --env staging <atlas> <kind> k=v…` queues a job and prints its progress.

## Core Architecture Concepts

The system uses a water/flow metaphor:

| Concept | Description |
|---------|-------------|
| **Dataswale** | Core data store (GeoJSON files organized by layer) |
| **Layer** | A single-typed dataset (points, lines, polygons, or raster) |
| **Delta** | A batch of changes to apply to a layer |
| **Inlet** | Imports external data into layers (OSM, Overture, local files) |
| **Eddy** | Transforms one layer into another (e.g., DEM → contours) |
| **Outlet** | Exports layers to products (webmap, PDF runbook, GeoPackage) |
| **Version** | A snapshot of the dataswale; `staging` is the working copy |

Data flows: `INLETS → LAYERS → (EDDIES →) OUTLETS`

### Asset Materialization

`atlas.materialize(config, asset_name)` routes by `fetch_type` (from the resolved config) to a materializer function. The registry is built at startup by merging `asset_methods` dicts from all modules:

```python
DEFAULT_MATERIALIZERS = (
    outlets.asset_methods | eddies.asset_methods |
    vector_inlets.asset_methods | raster_inlets.asset_methods |
    outlets_qgis_atlas.asset_methods
)
```

**Config resolution**: Each asset in `{atlas}_assets.json` has a `config_def` field that references a template in `shared_*.json`. The shared template is loaded first, then per-asset overrides are applied. Overrides must be **top-level keys on the asset**: a `config` block in the atlas source is discarded (`atlas.py:237`, #53 item 7), so read the built config to see what an atlas really runs. The merged result lives in `config['assets'][name]` at runtime. Use `atlas.create_config()` to inspect the merged result.

### Deltas

Delta files are stored at `deltas/{layer_name}/{source}__{timestamp}__{action}.geojson`. `source` is the inlet asset name or an interactive source (`webedit`, `email_photo`, `sheet_import`, … — `delta_provenance.SOURCES`). **Every delta names its source; `assetless` is refused for new writes** (legacy files read as `unrecorded`). Each delta also carries a `provenance` member with `base_version` (the newest published version when it was written), which is how "changed since the last publish" is answered. Write through `deltas_geojson.write_delta(config, layer, fc, action, source)`; `/delta_upload` clients send `source` alongside `apply`. Apply order is by the timestamp field (`delta_sort_key`), not the whole filename. Actions:
- `"create"` — append new features
- `"annotate"` — update properties on existing features (spatial: features the drawn polygon intersects)
- `"match"` — update properties by `atlas_id`
- `"reshape"` — replace geometry by `atlas_id`, properties untouched (webedit Reshape page; `python/reshape.py`)
- `"delete"` — remove features the drawn polygon intersects

`atlas_id` is stable across updates, because it lives in the layer file and deltas apply on top of it. It is **not** stable across a rebuild: the fresh inlet base gets new UUIDs. A rebuild re-runs inlets without replaying archived `work/` deltas, so hand edits drop out of the layer, though the files survive (#200).

Deltas are applied in timestamp order by `deltas_geojson.apply_deltas()`.

### Feature webmap links

Every vector refresh (`refresh_vector_layer`) rewrites `webmap_url` on every feature. `dataswale_geojson.FEATURE_URL_BUILDERS` picks the builder by layer name; the default is the centroid at zoom 17 with a pin. `regions` gets a share-view `?s=` link (the same state the Share button encodes) fitted to the region, with `l` listing only context layers so the regions outline is hidden. **Edit a link via `webmap_url_override`, not `webmap_url`** — the latter is overwritten on the next refresh. The runbook index and the webmap's Regions dropdown both read the stored `webmap_url`.

A layer's `polygon_shape` is applied to *every* polygon on each refresh (not only incoming deltas), so setting it and refreshing squares an existing hand-drawn layer. `raw` (the default) leaves polygons alone.

**Runbook regions want `square` (square on paper), NOT `square_degrees`.** `outlets_qgis_atlas` squares every region in EPSG:3857 before fitting it to the frame, so a paper square prints exactly as drawn; a degree-square prints ~1.3× taller than wide. The opposite claim ("a degree-square fills the page") came from #189's analysis of `outlets_qgis.outlet_regions_qgis`, which is not a registered materializer — verify against `outlets_qgis_atlas.py`, never `outlets_qgis.py`, when reasoning about runbook layout. Every runbook renders **Letter landscape** (220 × 212 mm frame beside the 55 mm side collar): the template's `page_size: A4`/`Portrait` is nested in the asset's `config` and ignored (#194).

### Versioning

`staging/` is the only editable version. Published versions are immutable snapshots created by `versioning.publish_new_version()`, which copies `staging/` to a timestamped directory and updates the `CURRENT` symlink.

## Project Structure

```
stewardship_atlas/
├── python/              # Core modules
│   ├── atlas.py         # Atlas creation and materialization
│   ├── webapp.py        # FastAPI REST API
│   ├── outlets.py       # Output generators (webmap, HTML, etc.)
│   ├── outlets_qgis.py  # QGIS PDF rendering helpers (not the materializer entry point)
│   ├── outlets_qgis_atlas.py  # QGIS materializer entry point — registers asset_methods
│   ├── vector_inlets.py # Vector data importers
│   ├── raster_inlets.py # Raster data importers
│   ├── eddies.py        # Data transformers
│   ├── dataswale_geojson.py  # Layer read/write operations
│   ├── versioning.py    # Version management and paths
│   └── utils.py         # Shared utilities
├── configuration/       # Atlas-specific configs
│   ├── shared_*.json    # Shared layer/asset/inlet/outlet definitions
│   ├── {atlas}_layers.json   # Per-atlas layer definitions
│   └── {atlas}_assets.json   # Per-atlas asset definitions
├── scripts/             # Build and utility scripts
├── infrastructure/      # AWS CDK deployment
├── documents/           # Documentation
├── notebooks/           # Jupyter notebooks for development
└── templates/           # HTML/JS templates for outlets
```

## Development Environment

### Server Safety Rules

**Never silently switch the server to an unrelated or old branch to access a script.** This is what the server-branch rules are protecting against: a prior incident where Claude checked out an old branch to reach a script that wasn't on main, and in doing so silently replaced live service files (`webapp.py` etc.) with stale versions. The five minutes to get the script onto main properly is never more expensive than that risk.

**If a script you need isn't on main, get it onto main first** (cherry-pick or merge) before running it on the server. Don't route around it.

**Temporarily checking out a feature branch for intentional testing is fine**, as long as it's deliberate and you switch back when done. The risk is silent, unintended branch switches — not intentional testing checkouts.

**Long-term goal: a proper staging environment** so testing doesn't require touching the production server at all. Not yet in place — work around it carefully for now.

**Be explicit about S3 trigger scope.** Any write to a watched prefix fires Lambda. Before writing a handler that moves files within the same bucket, check whether the destination prefix is also watched.

### Pre-Deploy Checklist for Lambda/S3 Changes

Before deploying any change to a Lambda handler or S3 trigger configuration, explicitly answer these questions:

1. **What prefixes does this Lambda watch?** (Check the CDK stack notification filter)
2. **Does the handler write to the same bucket?** (copies, moves, quarantine operations)
3. **Does any write destination fall under a watched prefix?** If yes, that write will re-trigger the Lambda — is that intentional?
4. **What happens if the Lambda is triggered on its own output?** Trace the execution path to confirm it terminates.

### Code Conventions

**Shared helpers go in `utils.py`.** When a utility function is needed in both a `python/` module and a `scripts/` script, put it in `utils.py` once and import it everywhere. Scripts use `sys.path.insert(0, str(Path(__file__).parent.parent / "python"))` — see `build_atlas.py`, `generate_attributions.py`, `ingest_s3_photos.py` for the established pattern.

**Additive changes should be additive.** When asked to add a new field or structure, preserve everything that was already there unless explicitly told to remove it.

### Current Workflow

Development happens in two locations:
1. **Local (Claude Code on macOS)**: Edit code, commit to git
2. **Remote server (emacs)**: Pull changes, run/test, sometimes edit directly

**Important**: Most functionality cannot be run locally due to QGIS dependencies and data paths. The deployed server at `/root/swales/` or `/root/swales_dev/` is the primary execution environment.

### Service Operation

Screen session names on the server:
```bash
screen -r app_{atlas}      # webapp
screen -r jupyter_{atlas}  # jupyter
```

Start unified webapp:
```bash
cd /root/swales_dev/app/python
SWALES_ROOT=/root/swales_dev ATLAS_DATA_BUCKET=scs-atlas-data \
DAGSTER_HOME=/root/dagster_home \
uvicorn --port 9000 --host 0.0.0.0 webapp:app --reload \
  --ssl-certfile /etc/letsencrypt/live/fireatlas.org-0001/fullchain.pem \
  --ssl-keyfile /etc/letsencrypt/live/fireatlas.org-0001/privkey.pem
```

**`--reload` has a race condition.** If the service was mid-flight during a `git pull`, `--reload` may not pick up the new code. Hard restart (kill screen session + relaunch) is required to guarantee new code is running (#214 drops `--reload`). Deploy loop: pull → hard restart → materialize. Restart from the laptop:

```bash
ssh -i ~/.ssh/SCSProd.pem ubuntu@54.241.152.98 'sudo pkill -f "[u]vicorn.*webapp:app"; sudo screen -S app -X quit'
ssh -i ~/.ssh/SCSProd.pem ubuntu@54.241.152.98 'cd /root/swales_dev/app/python && sudo screen -S app -d -m bash ../scripts/start_app.sh'
```

The `[u]` bracket matters: a bare `pkill -f "uvicorn.*webapp:app"` inside `ssh … bash -c "…"` matches and kills its own shell, leaving the API down. Always confirm `curl https://fireatlas.org:9000/publish-status?swale=kennedy` returns 200 afterwards.

**Ghostty + screen**: The server doesn't have Ghostty's terminfo. Run `TERM=xterm-256color screen` or add `export TERM=xterm-256color` to `~/.bashrc` on the server.

Start Jupyter:
```bash
cd /root/swales_dev/{atlas}/staging/outlets/notebook
jupyter notebook --config /root/swales_dev/{atlas}/staging/outlets/notebook/jupyter_notebook_config.py \
  --debug --allow-root --port {jupyter_port}
```
The `jupyter_notebook_config.py` must exist with SSL cert paths — Jupyter doesn't support SSL cert paths on the CLI.

### Server Paths

On the deployed server:
- Data root: `/root/swales/` (production) or `/root/swales_dev/` (development)
- Shared data: `/root/data/`
- Each atlas lives at: `{data_root}/{atlas_name}/`
- Versions: `{atlas}/staging/`, `{atlas}/CURRENT/` (symlink), `{atlas}/{timestamp}/`

### Web API Key Endpoints

| Endpoint | Purpose |
|----------|---------|
| `POST /delta_upload/{swalename}` | Store a delta; auto-applies (cheap layer refresh, no cascade) unless `apply: false` in payload |
| `GET /refresh?swale={name}&asset={name}` | Re-materialize a single asset |
| `GET /refresh_layer?swale={name}&layer={name}&mode=update\|rebuild&cascade=true\|false` | Dagster-graph layer refresh (background); needs `DAGSTER_HOME` for UI visibility |
| `GET /refresh-layer-status` | Poll refresh job progress (single-flight per process) |
| `GET /publish?swale={name}` | Async publish — materializes versioned outlets, creates snapshot, updates `CURRENT` |
| `GET /publish-status?swale={name}` | Poll publish job progress |
| `POST /save_config/{swalename}` | Persist config changes |
| `POST /delete_layer/{swalename}/{layer}` | Delete a layer + every reference (`layer_plans`). `{"dry_run": true}` returns the plan; a real delete needs `{"confirm": layer}` and refuses while anything depends on it. Data archived to `staging/deleted_layers/` (never hydrated into sessions; still written back). Not committed (#195) |
| `POST /import_sheet`, `GET /export_gsheet` | Google Sheets import/export |
| `POST /sql_query` | DuckDB query across layers |

### Git Workflow

1. Edit locally or on server
2. Commit; push when the server needs to see the changes or at the end of a meaningful working block
3. SSH to server, pull changes
4. Test/run on server

Keep commits focused — the deployed server may have uncommitted local changes.

**Plan lifecycle:** When a plan file is complete, move it to `~/.claude/completed_plans/` rather than deleting it.

## Email Inlet Pipeline

Pipeline: `scvfd@fireatlas.org` → SES → S3 `atlas-ingress/incoming/` → Lambda `atlas-email-photo-handler` → POST `/ingest/email_photo` on webapp → delta written → layer refreshed

### Subject and Body Format

The whole subject is the feature title (`email_inlet.parse_subject`). The layer comes from the **body**: a `layer: <name>` (or `layer=<name>`) line, or a first line that is just a layer name; other `field: value` lines set editable columns (`email_inlet.parse_body`). No layer, or an unknown one, falls back to `email_photo_default_layer` in the atlas GeoJSON (default `processing_sites`).

### Authorized Senders

**Anyone can submit** — `/ingest/email_photo` has no sender check (since 8f303be). `admin_emails` no longer gates email ingest; it still controls spreadsheet sharing. Per-purpose sender auth is #61 (and the field split #98).

### GPS Requirement

Photos must have GPS EXIF data. If missing, webapp returns 400. Bounce emails are currently **disabled** (see Pending Work). Users currently get no feedback when GPS is missing.

To verify GPS before sending: open photo in iOS Photos → swipe up → if a map thumbnail appears, GPS is present. iOS: Settings → Privacy → Location Services → Camera → While Using.

### SES Status

SES sandbox mode is still active (production access requested 2026-03-17). In sandbox mode, bounces fail with AccessDenied on non-verified recipients.

### Operational Scripts

- `scripts/trace_email.py` — trace recent invocations through SES/S3/Lambda/webapp
- `scripts/reprocess_email.py --list` — show emails stuck in ingress bucket
- `scripts/reprocess_email.py --inspect <key>` — show sender, subject, GPS status
- `scripts/reprocess_email.py <key>` — retrigger Lambda by copying S3 object with metadata change
- `scripts/ingest_s3_photos.py <atlas> s3://bucket/prefix/` — batch-ingest geotagged photos from an S3 directory; accepts `s3://bucket/path/to/batch.zip` to process a zip directly (images are extracted in-memory and uploaded to `scs-atlas-data`)

Issues #70 (combine trace/reprocess) and #71 (unified logging, re-enable bounces) cover planned improvements.

### SES Auto-Registration

On the box (main), `/create_atlas` appends `{slug}@fireatlas.org` to the `atlas-email-inlet` receipt rule set. On the cloud branch it is a step of the `create_atlas` job (`atlas_create.register_email_address`, run by the box worker), taken only on prod for a logged-in creator. EC2 role needs `ses:DescribeReceiptRuleSet` + `ses:UpdateReceiptRule` (in CDK stack).

### Technical Console Log

`/log/{swalename}` endpoint queries CloudWatch for recent Lambda invocations. Technical console fetches this live on page load. Implemented in `python/atlas_logs.py`.

## Usage Report (fireatlas.org/usage/)

Hourly GoAccess report of real visitors, deployed 2026-10-16. `scripts/usage_report.py` (cron `infrastructure/cron/fireatlas-usage`, installed as a copy in `/etc/cron.d/`) reads `/var/log/nginx/usage.log*`, drops SCS traffic and scanners, and writes `/var/www/usage/{index,report}.html`, served at `/usage/` behind the **scvfd admin** htpasswd.

- **`usage.log` is a second, http-level log** defined in `infrastructure/nginx/fireatlas.org`: combined format + `$host` + the `fa_owner` cookie. The stock `access.log` is untouched and has neither, so the report ignores it.
- **SCS exclusion:** visit `https://fireatlas.org/identify_as_scs` once per browser/phone (sets `fa_owner=1` on `.fireatlas.org` for 10 years). Fixed addresses go in `/etc/fireatlas/usage_exclude_ips` on the box — **not** in the repo, which is public.
- **Scanners:** any address that requests an exploit-probe path (`PROBE_RE`) is dropped entirely — that is ~80% of raw traffic.
- **QR codes:** print URLs with `?src=<tag>`; `index.html` tallies them. QR scans carry no referrer, so untagged codes are indistinguishable from typed URLs.
- Logrotate keeps **400** days (`/etc/logrotate.d/nginx` on the box, edited by hand; backup at `/root/logrotate.nginx.bak-20261016`). Logs are ~60 KB/day gzipped.

## AWS Infrastructure

### Accounts and Profiles

- **Atlas account**: 438886543302, profile `atlas` in `~/.aws/credentials` — since 2026-08-17 this is IAM user `atlas-laptop` (AdministratorAccess), **not** the account root. Root access keys were deleted (issue #164); root MFA is still not enabled.
- **Personal account**: 280439772481, profile `personal` — has Route 53 for fireatlas.org DNS only. Use it for DNS work rather than routing through the console.

### CDK Toolchain

`cdk` and `node` live at `~/.local/node/bin` (Node 24 LTS from the nodejs.org tarball — **not** Homebrew), exported from `~/.zshrc`. `~/.zshrc` is interactive-only, so scripts and cron won't see them.

```bash
cd infrastructure/cdk && cdk deploy <StackName> --profile atlas
```

- `cdk.json` runs the app as `../../.venv/bin/python3 app.py`, so a venv must exist at repo root with `infrastructure/cdk/requirements.txt` installed.
- **`aws-cdk-lib` is pinned to 2.255.0** — the last release supporting Python 3.9, which is all macOS CommandLineTools ships. Installing a modern Python is what unblocks the bump.
- `app.py` constructs *every* stack, so any synth needs the gitignored `infrastructure/lambda_build/` to exist (see Lambda Dependency Bundling below).

**Deploys touching IAM need a TTY.** CDK's approval prompt can't be answered from Claude Code's Bash tool *or* from `!` bash mode — both fail with "terminal (TTY) is not attached". So either run those from a real terminal, or **read the `cdk diff` together first and then tell Claude to pass `--require-approval never`**. Don't let Claude add that flag unilaterally.

### Lambda Dependency Bundling

No Docker available locally, so CDK `BundlingOptions` doesn't work, and container images are built in CI instead (see Cloud-Native Substrate). For the zip-based email inlet Lambda, pre-build deps manually:
```bash
pip3 install -r infrastructure/lambda/requirements.txt -t infrastructure/lambda_build/
cp infrastructure/lambda/email_photo_handler.py infrastructure/lambda_build/
```
Then `cdk deploy`. The `lambda_build/` dir is gitignored — but any `cdk synth` fails without it.

### IAM Summary

EC2 role (`atlas-webapp-ec2-role` / `atlas-webapp-instance-profile`, attached to i-088b520a5a06d51ac us-west-1):
- S3 PutObject on `scs-atlas-data`
- CloudWatch `logs:DescribeLogStreams` + `logs:GetLogEvents` on Lambda log group
- SES `ses:SendEmail` + `ses:SendRawEmail`
- SES `ses:DescribeReceiptRuleSet` + `ses:UpdateReceiptRule`

Lambda role: S3 GetObject + DeleteObject on `atlas-ingress`.

### S3 Buckets

- **`atlas-ingress`**: raw SES emails, 30-day lifecycle, Lambda triggered on OBJECT_CREATED for `incoming/` prefix; quarantine at `quarantine/no-gps/` (not under watched prefix)
- **`scs-atlas-data`**: permanent photo storage; `*/media/email_photos/*` is public-readable; upload uses `ContentType` + `ContentDisposition: inline` so images display in browser

### Route 53

DNS records for fireatlas.org are in the **personal** AWS account, not the atlas account. Hosted zone `Z053813635B6S6EHA5GKU`. For a CloudFront alias record the target zone ID is always `Z2FDTNDATAQYW2` — fixed globally, not something to look up.

ACM DNS validation can take ~30 minutes *after* the CNAME goes live. To tell "not saved yet" from "still propagating", query the authoritative nameservers directly (`dig +short CNAME <name> @ns-1514.awsdns-61.org`) — NXDOMAIN there means the record genuinely isn't in the zone.

### Cloud-Native Substrate (Phase 1, deployed 2026-08-17)

The serverless substrate from `documents/cloud_native_plan.md`. Live but **not customer-facing** — the EC2 box still serves every atlas. Runbook and per-stack detail: `infrastructure/cdk/README.md`.

Stacks (all **us-east-1**, since CloudFront requires its ACM cert there):

| Stack | Contents |
|---|---|
| `AtlasCloud-prod` | Buckets `scs-atlas-private-prod` / `scs-atlas-outlets-prod`, CloudFront `E1A5S5MB0K3FZG` (`next.fireatlas.org`), Cognito pool `us-east-1_aOHBCuAoc` with Google SSO + `{atlas}-{admin,internal}` groups, SQS `atlas-render-prod` + DLQ, API Lambda, ECR `atlas-api-prod` |
| `AtlasCert-prod` | ACM cert — separate because DNS validation is a manual record in the personal account |
| `AtlasGithubOidc` | GitHub OIDC provider + `atlas-github-deploy` role, trust scoped to `refs/heads/main` |

`env_name` context parameterizes the whole substrate, so `-c env_name=staging` gives a parallel instance — this is where the long-wanted staging environment comes from.

**CI/CD:** `.github/workflows/deploy-cloud.yml` — push to `main` touching `infrastructure/cdk/**` or `infrastructure/api/**` builds the API container, pushes to ECR tagged with the commit SHA, and runs `cdk deploy`. Auth is OIDC; no AWS keys are stored in GitHub. This is the mechanism that ends the live-checkout/`.git`-exposure/`--reload` class of problem — prod becomes an immutable image.

**Gotchas:**
- **The API's function URL is open (auth `NONE`), not OAC** (2026-11-21). OAC to a function URL makes every POST/PUT client send `x-amz-content-sha256`, so all POSTs through CloudFront 403'd (and showed as the login page). CloudFront instead adds `x-atlas-origin-token` (`atlas/origin-token-{env}`), and `webapp_auth.check_origin` refuses requests without it (401 `not_via_cloudfront`). Don't go back to OAC for the API.
- **Never set a custom `function_name` on a Lambda whose packaging might change.** Zip → container image is a *replacement*, and CloudFormation refuses to replace a custom-named resource. The API Lambda is deliberately unnamed; find it via the `ApiFunctionName` stack output.
- An empty outlets bucket returns **403, not 404** — OAC grants no `ListBucket`.

### Read Path to S3/CloudFront (Phase 2, `feature/cloud-phase2-s3-reads`)

`python/atlas_store.py` mirrors a published version's **public** outlets to `scs-atlas-outlets-prod` under `{atlas}/current/outlets/{name}/`, called from `versioning.publish_new_version()` after the local snapshot. Scope decisions and rationale live in `documents/cloud_native_plan.md`.

**Per-atlas cutover is a config flag** — add a `cloud` block to `{atlas}.geojson` (flows into the merged config via `config.update(props)` like any other property), then re-run `build_atlas.py config_only`:

```json
"cloud": {
  "enabled": true,
  "outlets_bucket": "scs-atlas-outlets-prod",
  "distribution_id": "E1A5S5MB0K3FZG",
  "outlets": ["webmap", "console", "3dview", "runbook"]
}
```

Absent or `enabled: false` → publish behaves exactly as before. Env fallbacks: `ATLAS_OUTLETS_BUCKET`, `ATLAS_DISTRIBUTION_ID`.

**`access` defaults to public, and that is a fail-open trap.** `atlas.py` does `.get('access', ['public'])`, so any outlet without an explicit `access` reads as public — including **`sqldb`, whose `atlas.db` contains every layer**, admin-only ones included. `stac` and `spreadsheet_export` default the same way. Always set `cloud.outlets` as an explicit allowlist rather than relying on tier alone; publishing on a *missing* `access` field logs a warning. The allowlist can only narrow — a protected outlet named in it is still refused.

**One outlet directory can hold more than one access tier.** `html` and `console` generate *all four* role variants (`public/`, `internal/`, `admin/`, `technical/`) into a single outlet directory, so the outlet's `access` field reads as public on the strength of its public variant while the same directory also holds the admin console — whose HTML spells out the mutating API surface. `atlas_store.PROTECTED_OUTLET_SUBDIRS` prunes those subdirectories at the first path segment. Found the hard way: kennedy's first publish put `html/admin/`, `html/internal/`, `html/technical/` and `console/admin/` on CloudFront unauthenticated.

**`bake_data: true`** on a webmap asset makes it copy its `in_layers` into the outlet's own `data/` dir and emit `data/{layer}.geojson` URLs, instead of pointing at `../../layers/`. Required before an outlet can be served standalone — otherwise publishing the outlet means publishing the whole raw layer tree. Only layers in `in_layers` are copied, which is what makes it fail-closed.

**Gotchas:**
- **Directory URLs need a CloudFront Function.** `default_root_object` only covers the distribution root, and an S3 origin behind OAC does no directory indexing — so `/kennedy/current/outlets/webmap/` 403s without the `atlas-directory-index-prod` viewer-request function that appends `index.html`.
- **The local `CURRENT ->` symlink is deliberately untouched.** The box serves from it and `reset_staging()` asserts `is_symlink()`. S3 gets a separate `{atlas}/current.json` pointer object instead.
- **Publish never fails on a failed S3 push** — `publish_public_outlets` logs and returns `{'status': 'error'}`. Check the publish log; a silent stale CloudFront copy is the failure mode.
- **`ListBucket` matters as much as the writes.** Pruning stale keys is what keeps `current/` a true mirror rather than an accumulating pile of removed layers.

### Backups (added 2026-08-19)

Until Phase 6 retires the box, its EBS volume `vol-09ea03f2f799ff5c6` is the **only** copy of the hand-collected dataswale. Config is in git and inlet-derived layers (OSM, Overture, LANDFIRE, terrain) are re-derivable; hydrants, watertanks, culverts, notes, road mileage and conversations are not. It had **never been snapshotted** before 2026-08-19 (baseline: `snap-0fc5567b996cce935`).

- `AtlasBackup` stack (**us-west-1**, with the volume — the cloud substrate is us-east-1) runs a DLM policy: daily retained 14, weekly retained 8. It targets the tag **`Backup=atlas-daily`** on the volume, not a hardcoded id, so a new volume is covered by tagging it.
- **`scs-atlas-outlets-prod` is versioned** (90-day noncurrent expiry). This matters because publish *mirrors*: stale-key pruning deletes keys the new plan omits, so a publish following a bad wipe on the box would propagate the wipe. Versioning is what makes the published copy a replica rather than a mirror.
- The threat is not only the open `:9000` API — a mistaken `clear_layer` or a volume failure loses the same data.

### Phase 2 Status and What's Next

**Phase 2a–2c complete (2026-08-21).** All eight atlases publish their public outlets to `scs-atlas-outlets-prod`, served by CloudFront at `next.fireatlas.org`. **No traffic goes there yet** — the box still serves everything.

Use `scripts/atlas_full_refresh.sh <atlas>` for the per-atlas sequence (config rebuild → webmap → staging check → console → publish → verify). It encodes the ordering and runs a role-variant leak check on every publish. `-y` skips the staging prompt.

**`console` has no root `index.html`** — all four role variants are subdirectories, so the public entry point is `console/public/`. Checking `console/` always 403s.

**2d moved to Phase 4** (#160). Its stated deliverable, "box goes private", is unreachable while protected outlets and the `:9000` API still live on the box. Next up is **Phase 3** (#159) — the S3 data-layer refactor; that issue's comment carries the full starting context.

## PMTiles and Terrain

PMTiles is the chosen tile format — single file, S3-compatible range requests, no tile server needed, MapLibre native support via `pmtiles://` protocol. Pre-generate on publish, serve static from nginx/S3. No runtime compute.

Two eddies in `eddies.py`:
- `hillshade_tiles` — raster basemap PMTiles
- `terrain_rgb_tiles` — Mapbox terrain-RGB for 3D view

`pip3 install pmtiles` is the only new server dependency (rasterio + gdal2tiles already present).

### Terrain-RGB Encoding

Mapbox format: `height = -10000 + (R*65536 + G*256 + B) * 0.1`

`(0,0,0)` = −10,000m. Any pixel written as zero becomes a 10km-deep pit on the map. Nodata must be handled before encoding. OpenTopography COP30 sometimes has coverage gaps written as exactly `0.0` with `nodata=None` — treat `elevation == 0.0` as nodata for mountainous atlas regions where genuine sea-level elevation won't appear.

### Tile Artifacts and Auto Min-Zoom

`gdal2tiles.py` fills tile area outside the raster extent with zeros (= −10km terrain pits). For a small atlas, a low-zoom tile covers a huge area — mostly zeros.

Fix: `_auto_min_zoom()` raises min_zoom until tiles are at least ~25% covered by the DEM:
- Formula: `ceil(log2(90 / dem_width_degrees))`
- 100-acre atlas → z12; county-scale → z8

Even with correct min_zoom, partial tiles at DEM edges still have zero-fill. `terrain_dem_inlet` in `raster_inlets.py` fetches COP30 for the union bbox of all tiles at min_zoom that cover the atlas — terrain-RGB then perfectly fills the tiles.

### 3D Geometry Source

The 3D view uses the AWS Open Data global terrain tile service (Terrarium encoding, `https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png`, max z15). This gives seamless terrain at atlas boundaries and ~10m resolution for US atlases. No local terrain-RGB tiles are generated or stored.

Hillshade PMTiles (for the 2D basemap visual texture) remain local and are unaffected — they are a separate pipeline from terrain geometry.

### PMTiles Technical Notes

- PMTiles URL must be absolute for HTTP range requests. Use `new URL(relPath, window.location.href).href` — works from staging, CURRENT, or any published version.
- `pmtiles.writer.Writer.write_tile(tile_id, data)` takes a single tile_id integer. Use `pmtiles.tile.zxy_to_tileid(z, x, y)`.
- `gdal2tiles.py --xyz` generates XYZ tiles (not TMS y-flipped). Use this for PMTiles.
- `gdal2tiles.py` is at `/usr/bin/gdal2tiles.py` on server.
- `3dview.py` can't be imported directly (digit prefix). Use `importlib.import_module('3dview')`.

## COG Raster Layers

Cloud-Optimised GeoTIFFs (COGs) are the mechanism for serving custom raster data (canopy density, ladder fuel, flow accumulation, etc.) via MapLibre. The pipeline is a three-step asset sequence in the per-atlas assets JSON:

```
s3_geotiff inlet  →  tiff_to_cog eddy  →  s3_upload outlet
```

Each step must be a separate named asset. Example from `fhe_assets.json`:

```json
"canopy_density":       { "type": "inlet", "config_def": "s3_geotiff", "s3_bucket": "...", "s3_key": "..." },
"canopy_density_cog":   { "type": "eddy",  "config_def": "tiff_to_cog", "in_layer": "canopy_density", "out_layer": "canopy_density" },
"canopy_density_s3":    { "type": "outlet","config_def": "s3_upload",   "in_layer": "canopy_density" }
```

The layer definition in `{atlas}_layers.json` needs `"cog": true` and a `cog_color` string:

```json
{ "name": "canopy_density", "geometry_type": "raster", "cog": true, "cog_color": "BrewerYlGn9,0,100,c" }
```

### `cog_color` format

`"{BrewerPalette},{min},{max},{mode}"` where mode `c` = continuous ramp. Min/max are the data range mapped to the palette endpoints.

Use `auto` for either value to read from a `stats.json` sidecar written by `tiff_to_cog`. `_resolve_cog_color()` in `outlets.py` substitutes the values before building the COG source URL. `auto` is the preferred approach for data with unknown or wide value ranges.

### `stats.json` sidecar

Written by `tiff_to_cog` at `layers/{layer_name}/stats.json` after every COG conversion:

```json
{ "min": 6.9078, "max": 13.122, "nodata": -9999.0, "log_transformed": true }
```

### Log transform

For rasters with heavily skewed distributions (e.g. flow accumulation), set `"log_transform": true` in the per-atlas eddy asset config. `tiff_to_cog` applies `log1p` to valid pixels before gdalwarp and stores log-space values in the COG. `stats.json` reflects the log-space range, so `auto` in `cog_color` maps correctly. The stored pixel values are transformed — see issue #97 for the planned `setColorFunction` fix that avoids data modification.

### Nodata handling

`tiff_to_cog` propagates the source raster's nodata value into the COG. MapLibre renders nodata pixels as transparent. If the source has no nodata metadata but contains sentinel values, the nodata value must be set explicitly in the inlet config or pre-processing step.

### Materialization order

```
atlas.materialize(config, 'canopy_density')      # fetch from S3
atlas.materialize(config, 'canopy_density_cog')  # convert to COG + write stats.json
atlas.materialize(config, 'canopy_density_s3')   # upload to scs-atlas-data
atlas.materialize(config, 'webmap')              # picks up new layer; resolves auto range
```

## Config and Materializer System

### atlas_config.json is Always a Build Artifact

`{atlas}_layers.json`, `{atlas}_assets.json`, and all `shared_*.json` files are **inputs** to `build_atlas.py`. The merged result is `staging/atlas_config.json`, which is the running system's source of truth. **Any change to any of these files requires re-running `build_atlas.py config_only` before the change takes effect.** There is no runtime merge.

### Which QGIS File Does What

Two QGIS outlet files exist — easy to confuse:
- `outlets_qgis.py` — rendering helpers and shared logic; **not** the materializer entry point
- `outlets_qgis_atlas.py` — the materializer entry point; imports `outlets_qgis` as a helper; **registers `asset_methods`**

New materializers must be registered in `outlets_qgis_atlas.asset_methods`.

### Common Failure Modes

- `KeyError: 'fetch_type'` — `atlas_config.json` hasn't been rebuilt after a source config change
- `KeyError: '<fetch_type_name>'` — function registered in wrong module, or missing from `asset_methods`
- Adding a `config_def` in per-atlas assets but forgetting the corresponding entry in `shared_*.json` — fails silently or partially

Adding a new materializer requires: function → registered in `asset_methods` → `config_def` in `shared_*.json` → reference in per-atlas assets JSON → re-run `build_atlas.py config_only`.

## Unified Webapp Gotchas

- **`apiurl` vs `base_url`**: `base_url` includes the path (`fireatlas.org/scvfd`), so `${base_url}:9000` creates malformed URLs. Pass `apiurl` (from `app_url` in config) separately to templates.
- **Stale `atlas_config.json`**: always check the live config on the server — it's stale if `build_atlas.py config_only` hasn't been re-run after source changes.
- **htpasswd cascade**: after any roles change, re-run `build_atlas.py config_only` on server to regenerate htpasswd files.
- **CDK security changes**: need `--require-approval broadening` flag.
- **Certbot chicken-and-egg**: comment out SSL nginx directives before first certbot run.

## QGIS Label Filtering

All options live in the per-atlas `{atlas}_layers.json` and are read by `apply_basic_styling()` in `outlets_qgis.py`.

| Option | Type | Effect |
|---|---|---|
| `add_labels` | bool | Enable labels at all |
| `label_deduplicate` | bool | Only label the lowest-`$id` feature per unique label value |
| `avoid_label_collisions` | bool (default true) | QGIS collision avoidance; false = show all labels |
| `labels_avoid_features` | bool (default false) | Labels treat features as obstacles |
| `max_labels` | int | Hard cap on total labels shown for this layer |
| `label_expression` | string | **Most powerful.** Raw QGIS expression; NULL return suppresses label. Use this first for non-trivial filtering. |
| `label_color` | [r, g, b] | Overrides default label color |
| `qgis_width_scale` | float | Multiplies line width (roads, creeks) |
| `qgis_width_units` | `"mm"` | Read `vector_width` as paper width (0.12 mm/unit × `qgis_width_scale`), like the webmap's pixels. Default is ground **metres**, so thickness varies with page scale — a 9 m road is a hairline on a 6 km page |
| `label_buffer` | bool or mm | White halo around label text; `true` = 0.6 mm |

Line labels with no `label_color` default to **white with no buffer** — invisible on white paper. Any linestring layer with `add_labels` needs a `label_color` in PDF output.

`cog: true` raster layers load from the box's local `{layer}.cog.tif`/`.tiff` first, then `cog_url`, then the `s3_upload` location (`map_style.qgis_cog_sources`). `blend_percent` is a dead key in the QGIS path; the halftone basemap is `qgis_opacity` on the raster layer.

`label_deduplicate` uses PAL expression: `if($id = minimum($id, group_by:="<field>"), "<field>", NULL)` — aggregate runs across the whole layer. Works well for buildings/addresses; less predictable for per-cell gazetteer context.

**WVFD brittleness warning**: Label collision tuning felt brittle. If label layout regresses, likely culprits: `displayAll`/`avoid_label_collisions` interaction, QGIS version PAL differences, `max_labels` stacking with collision avoidance, aggregate expressions behaving differently when atlas clipping is active.

## Feature Branches and Pending Work

### feature/atlas-create (pushed 2026-04-04, not yet merged or deployed)

`/create` page on fireatlas.org: draw a bbox, enter a name, submit → atlas created with starter layers, materialized (html/webmap/webedit), redirect to public console.

Manual step required on server before deploying nginx changes:
```bash
htpasswd -bc /root/swales_dev/roles/shared.htpasswd admin admin
htpasswd -b  /root/swales_dev/roles/shared.htpasswd internal internal
```

### pmtiles-terrain branch

Superseded by `feature/aws-terrain` — switched directly to AWS Open Data terrain instead of local PMTiles. Both branches merged to main.

### Pending Issues

| Issue | Area | Status |
|---|---|---|
| #70 | Combine `reprocess_email.py` + `trace_email.py` | Open |
| #71 | Unified logging + re-enable bounce emails | Open |
| #67 | Legend "only rendered" toggle doesn't restore unchecked-layer state | Open |
| #64 | Lambda memory 128MB→512MB CDK deploy | Open |
| #52 | Layer management | Open |
| #53 | Config simplification | Open |
| #43 | Email address configurability | Open |
| #42 | Edit map refresh | Open |
| #41 | Edit map shows all layers | Open |
| #40 | Delta /work subdir | Open |
| #34 | Overture S3 release path auto-update (~monthly) | Open |

### Stuck Emails

Three emails are stuck in the ingress bucket — retrigger after confirming Lambda memory fix (issue #64) is deployed:
- `a0d6bl15`
- `dl2t1n7q`
- `v8a3cpdhj`

Use `scripts/reprocess_email.py <key>` to retrigger.

### Bounce Emails

Currently **disabled** (`_send_bounce` calls commented out in webapp). Users get no feedback when GPS is missing. Issue #71 covers redesign and re-enablement.

### Westport Config Files

- `wvfd_dev_assets.json` is canonical for Westport assets (more complete than `wvfd_assets.json`)
- `wvfd_dev_layers.json` is canonical for Westport layers (`wvfd_layers.json` is missing `roads_candidates` and `private_notes`)

## Key Dependencies

### Python (`python/requirements.txt`)

- `geojson`, `shapely` - Geometry handling
- `duckdb` - Spatial queries and joins
- `geopandas` - GeoDataFrame operations
- `requests` - HTTP fetching
- `overpass` - OpenStreetMap queries
- `Pillow` - Image processing (sprites)
- `mercantile` - Tile calculations
- `pystac-client`, `planetary-computer` - Raster data sources
- `pmtiles` - PMTiles generation
- `anthropic>=0.25.0` - NL→SQL feature (`POST /sql_generate/{swalename}`)

### QGIS (System Dependency)

QGIS with Python bindings is required for PDF generation (`outlets_qgis.py`). On the server, QGIS was installed via system packages (not pip).

Key QGIS notes:
- Set `QT_QPA_PLATFORM=offscreen` for headless rendering
- Expect segfaults on exit in offscreen mode (PDFs are complete before this)
- QGIS renders directly from full datasets (no intermediate extraction needed)

### Infrastructure (`infrastructure/requirements.txt`)

- `aws-cdk-lib` - AWS CDK for deployment

## Creating/Configuring Atlases

Atlases are created by combining:
1. A GeoJSON FeatureCollection defining the region and metadata
2. Layer definitions from `configuration/{atlas}_layers.json`
3. Asset definitions from `configuration/{atlas}_assets.json`
4. Shared configs from `configuration/shared_*.json`

### Creating a New Atlas

```python
import atlas
import json

gj = json.load(open("my_region.geojson"))

config = atlas.create(
    feature_collection=gj,
    data_root="/root/swales",
    layers_path="configuration/myatlas_layers.json",
    assets_path="configuration/myatlas_assets.json",
    shared_dir=Path("/root/data")
)
```

`atlas.create_config()` does `config.update(props)` for all GeoJSON feature properties — any new field in `{atlas}.geojson` flows into `atlas_config.json` automatically. Edit the GeoJSON, then `build_atlas.py config_only` — never edit `atlas_config.json` directly.

### Materializing Assets

```python
import atlas
import json

config = json.load(open("/root/swales/myatlas/staging/atlas_config.json"))
atlas.materialize(config, "dem")       # inlet
atlas.materialize(config, "gdal_contours")  # eddy
atlas.materialize(config, "webmap")    # outlet
```

**Known asset method keys**:

| Key | What it generates |
|-----|-------------------|
| `console` | All console variants (technical, admin, internal, public) — all four generated together. Also renders the shared help pages and manuals into `/local/documents/`. **Do not use `technical_console`, `admin_console`, etc. — they don't exist.** The old `html` outlet is retired (see Decisions). |
| `webmap` | MapLibre webmap |
| `webmap_private` | Private variant of webmap |
| `webedit` | Web editing interface |
| `runbook` | PDF runbook (non-QGIS) |
| `sqlquery` | SQL query outlet |
| `jupyter_notebook` | Jupyter notebook outlet |
| `config_editor` | Config editor UI |
| `3dview` | 3D terrain view (set `in_layers`/`visible_layers`, #232) |
| `overlook` | Public progress page (`overlook.py`): headline numbers, changes since the last release (from delta provenance), field photos, products table. Materialize last, after the outlets it reports on. Only public layers; derived GeoJSON is property-allowlisted. Spike, kennedy only — `documents/development/homepage_design.md` |
| `game_kit` | Printable local Wildfire Resilience board game (36×24 board PDF, local chance cards, readiness check). Roads filtered in DuckDB (`game_roads.py`: `road_filter` category + roads serving safe locations/helispots/landmarks/≥`residence_min` buildings), spaces from the road graph (`game_board.py`, ~32 spaces across), cards/pages in `game_kit.py`, render in `outlets_game_kit.py`. Layers map to game roles via the asset's `roles`. Any role left out is found by conventional layer name. Safe locations are a hand-edited point layer seeded by the `game_safe_exits` inlet (edge crossings per road network; re-run skips existing points); with no such layer, exits are generated in memory at build. Roads with no route to safety are drawn in red (see `documents/game_kit.md`) |

**Outlet build order**: `webmap` must come before `console` — the console checks if `outlets/webmap/index.html` exists at generation time.

### Notable fetch_types

**`h3_grid`** (`vector_inlets.py`) — generates a hexagonal H3 grid covering the atlas bbox at a fixed resolution. No input layer required. Config: `resolution` (int, required), optional `out_layer` (defaults to `h3_grid_r{resolution}`). Each hex feature carries `h3_index` and `h3_resolution` properties — the join key for downstream aggregation.

**`ssurgo_enrich`** (`eddies.py`) — enriches a layer with NRCS soil properties via the SDA REST API. Writes `ssurgo_mukey`, `ssurgo_compname`, `ssurgo_drainagecl`, `ssurgo_ph`, `ssurgo_om`, `ssurgo_sand/silt/clay` onto each feature. Works on Point layers (direct lookup) and Polygon/MultiPolygon layers (centroid used for lookup). Config: `in_layer` (required), `out_layer` (defaults to `in_layer`, i.e. enriches in place).

**`h3_count`** (`eddies.py`) — hex-bins other layers onto an H3 grid. Config: `in_layer` (a grid with `h3_index`, e.g. from `h3_grid`), `in_layers` (list of layers to count; named so Dagster sees them as inputs), `out_layer`. Writes a copy of the grid with `{layer}_count` per cell (0 kept). Works for any vector layer. Each feature goes to exactly one cell via its centroid → `latlng_to_cell`: an O(N) index join with no point-in-polygon test. Polyfill would drop features smaller than a cell or double-count edge ones. Writes a separate layer because the grid is delta-built and a refresh of it would wipe in-place counts. South_fork_eel has two reference instances: `buildings_count_h3_r8` and `inaturalist_threatened_count_h3_r9`. To refresh after a counted layer changes, use `/refresh_layer?layer=<counted layer>&mode=rebuild&cascade=true`. Never re-`/refresh` an `h3_grid` inlet: a re-run appends a duplicate grid (its old deltas are `assetless__…`; new ones carry the asset name).

**`h3_count` sparse mode** — give `resolution` and no `in_layer` and only occupied cells are written. Use it for fine resolutions: a full r11 grid over SFE would be ~370k cells / ~190 MB, while sparse `buildings_count_h3_r11` is 3,142 cells.

**`h3_raster_stats`** (`eddies.py`) — raster counterpart of `h3_count`. `in_layer` is a grid, `in_layers` lists raster layers; each cell gets `{layer}_mean`, `{layer}_p{percentile}` (default 95) and `{layer}_coverage`. Pixels are assigned by centre-in-cell mask at full resolution, read per cell by window, and only cells whose bbox meets the raster are read. Cells below `min_coverage` (default 0.5) are dropped. A layer with `cog_url` is read remotely over `/vsicurl/`. Reference: SFE `canopy_height_lidar_h3_r9` (coloured by p95 — mean mixes canopy gaps with height).

**`h3_cells`** (`eddies.py`) — indexes an existing vector layer by H3 cells. Takes `in_layer`, produces a new polygon layer of hex geometries, one per H3 cell, with all original feature properties copied. Use `h3_grid` instead if you just want a blank coverage grid.

## Current Atlases

- `wvfd` / `wvfd_dev` — Westport Volunteer Fire Department. Recent paying contract; significant code, config, and data changes that need to be propagated back to SCVFD. Use `wvfd_dev_*` config files as canonical.
- `scvfd` — Original and anchor customer. Personal connection (community VFD). No current funding but important — friendly testers and the reference implementation.
- `MineralKinsey` — Fire safe council
- `kennedy`, `wildwood` — Other customers

Each has corresponding `*_layers.json` and `*_assets.json` in `/configuration`.

## Architecture Notes

**Static-first**: Once generated, outlet files are static and can be viewed offline. The webapp/API is only needed when modifying data or publishing.

**Actual on-disk layout**:
```
/data/swales/
  {atlas}/
    app/              ← git checkout of repo (code + shared config)
    CURRENT -> ...    ← symlink to active published version (atlas root level)
    staging/          ← only editable version
      atlas_config.json
      local -> ...    ← symlink to shared local data
      deltas/, layers/, outlets/
    2026-02-11/       ← immutable published snapshot
```

**Deployment model (current)**: Unified webapp — single uvicorn at `fireatlas.org:9000`, `SWALES_ROOT=/root/swales_dev`, path-based URLs. All atlases served from one process. Per-atlas model retired.

**Future direction**: Scale-to-zero: static data on S3/CloudFront, API/compute only active during edit sessions. Lambda container images or ECS Fargate. Don't make decisions in config/S3/routing work that close this door.

**S3 status**: Partially underway. Files currently served from S3; goal is to make S3 a proper data backend. Key wrinkle: current structure relies on symlinks (`local ->`, `CURRENT ->`); S3 doesn't support symlinks. The `app/` tree belongs in a container image, not S3.

**Logistics eddy**: Exists as a notebook only — not yet a proper eddy in `eddies.py`. Fuel reduction/biochar logistics modeling; commercially interesting.

**Dagster history**: Originally orchestrated with Dagster. The uniform asset method signature and `asset_methods` dict are intentional Dagster scaffolding — preserve this pattern. Old integration code at `Salmon-Creek-Systems/internal`, `python/atlas_dagster.py`. When restored, Dagster coexists with notebooks and the web console — it handles recurring maintenance and dependency-driven orchestration.

## Commands

### Run tests (locally, no QGIS required)
```bash
cd python
python -m pytest tests/            # all tests
python -m pytest tests/test_foo.py # single file
```

### Run end-to-end tests (against live server, read-only)
```bash
cd python
ATLAS_NAME=kennedy \
ATLAS_BASE_URL=https://fireatlas.org \
ATLAS_API_URL=https://fireatlas.org:9000 \
ATLAS_USER=admin ATLAS_PASSWORD=admin \
pytest tests/test_kennedy_e2e.py -v
```
Install deps once: `pip3 install -r requirements-dev.txt --break-system-packages && playwright install chromium`

### Atlas CLI
```bash
python scripts/build_atlas.py --help
```

## Testing

Tests exist in `python/tests/` but haven't been run recently. Strategy going forward:

1. **Priority**: Simple unit tests for core modules first (`utils.py`, `versioning.py`, `deltas_geojson.py`)
2. **Later**: Integration tests, then system-level tests
3. **Framework**: unittest (existing) / pytest (preferred going forward)

## Known Challenges & Gotchas

### Filesystem Complexity

The system relies heavily on symbolic links (`local/` → shared data, `CURRENT/` → active version), directory creation with specific permissions and `.htpasswd` files, and path resolution that differs between local repo and deployed server. When debugging path issues, check `versioning.py`.

### Config File Manipulation

Atlas configs are built dynamically. The actual runtime config (`atlas_config.json`) may look different from the template files. Use `atlas.create_config()` to inspect. Always fetch live config from `https://fireatlas.org/{atlas}/staging/atlas_config.json` — the source files are not what the code runs from.

### QGIS Environment

QGIS Python bindings must be installed at system level (not virtualenv). Requires specific environment variables. `qgis_init()` in `outlets_qgis.py` handles initialization.

### Local vs Remote Paths

Code references paths like `/root/swales/` which don't exist locally. For local development: mock filesystem operations, use test fixtures with relative paths, or work on modules that don't require the full data tree.

### Layer Config: Zoom Visibility

- **`vis: {"minzoom": N}`** — applied to both geometry layer AND label layer
- **`label_minzoom` / `label_maxzoom`** — overrides zoom range on the label/icon layer only

### MapLibre Legend Library (`@watergis/maplibre-gl-legend`)

- **Pinned to `@2.0.7`** in `map.html` and `edit_map.html`. `@latest` became 3.0.0 on 2026-11-03, which dropped the UMD build, so `MaplibreLegendControl` went undefined and every webmap broke. Keep CDN URLs version-pinned (#230).
- "Only rendered" checkbox class: `maplibregl-legend-onlyRendered-checkbox`
- Default position: `top-right` (our code places it at `bottom-left`)
- **Known bug**: unchecked layers reappear when toggling "only rendered" off then on (issue #67)
- Avoid broad CSS selectors on `.maplibregl-ctrl-bottom-left input[type=checkbox]` — hits all layer visibility checkboxes

### Template Copy

`cp -r src dst` when `dst` exists copies `src` INTO `dst`, not over it. Use `shutil.copytree(src, dst, dirs_exist_ok=True)` — already fixed in `outlets.py`.

## Priority Work Areas

1. **Local Development Setup**: Currently can't run much locally. Need better mocking, fixtures, or containerization.
2. **QGIS Deployment**: Installation is manual and fragile. Consider Docker or better orchestration.
3. **Atlas Creation Workflow**: `create()` and `create_config()` in `atlas.py` could be more streamlined.
4. **Testing Infrastructure**: Get unit tests running. Start with `utils.py`, `versioning.py`, then expand.
5. **Documentation**: Keep `documents/` up to date as the system evolves.

## Common Operations

### Refresh a layer from deltas
```python
import dataswale_geojson
import deltas_geojson as deltas

dataswale_geojson.refresh_vector_layer(config, 'roads', deltas.apply_deltas)
```

### Read layer data
```python
fc = dataswale_geojson.layer_as_featurecollection(config, 'hydrants')
```

### Generate webmap
```python
atlas.materialize(config, 'webmap')
```

### Publish a version
```python
import versioning
versioning.publish(config)  # Creates timestamped version, updates CURRENT symlink
```
