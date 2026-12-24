# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Stewardship Atlas

A geospatial data management system for creating and maintaining fire safety atlases. Each atlas serves a different customer (fire departments, fire safe councils) with customized layers, styling, and outputs.

## Quick Links to Documentation

- **New Cloud City**: `documents/new_cloud_city.md` - Technical tour of the cloud deployment (2026-12-18): buckets and one atlas broken out, request routing, data in/out, publishing, security layer by layer; many mermaid diagrams
- **System Architecture**: `documents/architecture.md` - What runs where (as built, 2026-12): components, sessions and jobs, S3 layout, diagrams. **Start here.**
- **Simplification Review**: `documents/development/simplification_review.md` - Code and architecture simplification ideas after the migration; nothing started
- **Developer's Guide**: `documents/developers_guide.md` - Configuration, layers, assets, email pipeline
- **Technical Architecture**: `documents/atlas_technical_architecture.md` - Core concepts and implementation details
- **Data Architecture**: `documents/data_architecture.md` - Conceptual model: layers, assets, deltas, refresh, versions
- **Data Interaction Guide**: `documents/data_interaction_guide.md` - All the ways to view/edit data
- **QGIS Outlets**: `documents/qgis_outlets.md` - PDF generation with QGIS
- **Roadmap**: `documents/roadmap.md` - Strategic project roadmap
- **Cloud-Native Plan**: `documents/cloud_native_plan.md` - The migration, phase by phase; done through 5b (2026-12-04), 6b (delete the box) waits on Scot
- **CDK Runbook**: `infrastructure/cdk/README.md` - Stacks, toolchain, first-deploy steps
- **Land-Protection Clusters**: `documents/development/atlas-clustering-design.md` - Neighbor clustering for conservation options; §10.1 is the scvfd prototype (`scripts/land_clusters/`)
- **Federation v2 Design**: `documents/development/federation_v2_design.md` - Post-cloud, one layer with many sources; design only (#224)

## Decisions & Constraints (2026-10)

- **A version is a complete, usable snapshot at every access tier** (Scot, 2026-12-18). Anyone uses its public part; an atlas member uses all of it, public and private. Private data is part of the version and often its most important part. Staging is the working copy, never the way members see published data. Visibility has two tiers, public and members; admin is a capability (what you may change), not a visibility tier, so there is no admin-only data. Since 2026-12-18 a version's private part is served to members from the stamped archive (viewer function rule 9, `member_routes.py`, the member cookie; verified on grange); versions published earlier serve only their public part. Check any change to publish, serving, access or consoles against this definition (`documents/data_architecture.md`, Versions and publish). Plan: `documents/development/versions_and_access_design.md`.

- **The old `html` console is retired.** Every atlas builds `console`; starters, `/create`, full builds and `atlas_full_refresh.sh` materialize it instead. nginx 301-redirects `…/outlets/html/…` → `…/outlets/console/…` (old bookmarks, QR codes, printed runbooks) and gates `console/(admin|internal)` with the same htpasswd files the html console used. The stale `html/` dirs stay on disk until the cloud cutover — don't delete them, don't link to them. Home links go to `../console/public/` (incl. webedit, for now).
- **`versioned_outlets` must stay `[]`** on every atlas. It is a publish *copy filter* (#131 C9); the old `["html", "webmap"]` would drop the console from every version and the S3 push. `tests/test_json_configs.py::test_active_atlas_configs_are_current` enforces it.
- **Active atlases** (kept current; listed in that test): scvfd, kennedy, westport, fhe, gilhamhike, king_range, napachar, south_fork_eel, abi_demo, mineralkinsey, nfsc_refugia, angelo, sherwood_ranch, grange (14; `config_checks.ACTIVE_ATLASES` is the list the code uses, and it also drives the Cognito groups). **Abandoned — don't update or migrate:** samuelsloop, layt1, king_range_hike, wildwood, ft*, south_fork_eel_2026_10_02, the box's backup/test dirs, and (dropped 2026-11-19) mather, isf_920, laytonville, cahto_creek_ranch. All active atlases are single-file `configuration/{atlas}.geojson`, have `show_user_location` on every webmap.
- **`/create` writes `configuration/{slug}.geojson`** in the shared checkout (not `staging/atlas.geojson`), because every console layer action and `atlas_full_refresh.sh` read the source from there. Still uncommitted on the box like other console edits (#195). On older `/create` atlases, `staging/atlas.geojson` is a stale birth copy — the repo file is the source.
- **Help pages:** every `documents/help/*.md` starts `# Title`, then `<!-- audience: user|admin|developer -->`, then `<!-- section: viewing|managing|sharing -->` (`python/help_docs.py`). The section decides where a page is listed on the `/help` index (Scot, 2026-12-09: "managing" is a dataset's content and configuration, so Create Atlas and Edit Configuration go there; federation is sharing). The consoles no longer list help topics in the main panel (2026-12-17): the sidebar's **About This Atlas** section (a plain heading, not collapsible) holds a collapsible **Help** list — Getting Started, User Manual, Admin Manual, All Help Topics — and `getting_started` is pinned first on the index (`help_docs.PINNED_FIRST`). The manuals (`user_manual.md`, `admin_manual.md`) are short narrative that links to help pages instead of repeating them; `user_guide.md` is now `developers_guide.md`. In-app `?` links open the most specific page in a new tab (`/local/documents/help/{page}.html` or a manual `#section`). `tests/test_help_docs.py` fails on a missing or unknown tag, an unlinked page, or any `?` whose target or anchor doesn't exist — add the page and a manual link together.
- **Per-atlas links in help pages (2026-12-16, internal #323):** a help page is shared by every atlas, so write its address as `` `https://fireatlas.org/ATLASNAME/…` `` in code text. The console sidebar's Getting Started and All Help Topics links add `?atlas=<id>`, `templates/js/help_atlas.js` turns those addresses into live links and carries `?atlas=` on to the index's page links; without it the page reads ATLASNAME. Screenshots in `documents/images/help/` are retaken with `scripts/help_screenshots.cjs`.
- **Admin console Atlas Area panel (2026-12-17):** the bbox on a USGS Topo map (pan/zoom only) and a browser-built `{atlas}_area.geojson` download — one Polygon Feature from `outlets.atlas_area_feature`, for adding the area as a region elsewhere. The geometry is `dataswale.bbox`, not the original boundary polygon.
- **STAC Browser at `/local/stac/` (2026-12-17):** our own copy of radiantearth/stac-browser (v5.2.1), a static client that reads the published STAC catalogs (`{atlas}/catalog/catalog.json`; the site catalog `catalog/catalog.json` is its home) from the same origin, so no server and no CORS. Scot chose self-hosting over the github.io copy (which would need CORS) and committing the build (`templates/stac_browser/`, no source maps, ~8.7 MB) over building in CI. Rebuild only with `scripts/build_stac_browser.sh` (hash routing, `pathPrefix` `/local/stac/`; v5 takes settings as `SB_*` env vars, not CLI flags), then `publish_site_assets.py`. `scripts/stac_browser_probe.cjs` loads a build headlessly. The console's Downloads section is now **Data**: on internal and admin consoles, after a first publish, it opens with **Browse STAC Catalog** (`#/external/<host>/<atlas>/catalog/catalog.json`). Non-public layers are listed in the catalog with metadata (accepted for now, #289); thin metadata is #288.
- **The console's Admin link always goes to `staging/`** (Scot, 2026-12-16): a published dataset is entirely static, and publishing leaves `console/admin` out, so `../admin/` was a 404. Each atlas picks it up when its console is rebuilt and published.
- **Customer-facing copy uses US spelling.**
- **Release letters are also help pages (2026-12-18, `release_notes.py`).** Each `documents/release_notes/{period}.txt` is the email as sent and stays the one source; `publish_site_assets.py` renders it to `/local/documents/release_notes/{period}.html` (subject → title, greeting dropped, ALL-CAPS or dash-boxed headings → sentence case, everything from the `NOT FOR SENDING` block on left out, help-page URLs shown by title) plus an index linked from both manuals, the help index and the console's Help list ("What's New"). Write help links in a letter as full `https://fireatlas.org/local/documents/help/{page}.html` URLs; `test_release_notes.py` checks they exist. Publishing the site assets makes every letter in the folder public, drafts included.
- **Federation v2 is design only and post-cloud (#224).** No branch or code until Scot says to start, and don't design for the box. Federated features are read-only to the consumer and consumer-side changes are out of v2, because a real answer needs the delta rethink (#223). Don't add anything just to prohibit chains; they're expected eventually. All share changes wait for the source's next publish, which keeps the data flow simple. `documents/federation-overview.md` still describes v1.
- **Evacuation Game (`game_kit`) runs on any atlas, using only what the atlas has.** Scvfd's board moved to the `evac_game` atlas (2026-12-22). The atlas bbox is the game world: don't add data, connect roads across the crop, or add a connector step. A road reaching the edge is an exit there, and each clipped piece is judged on its own network. One main-network exit is a real finding the readiness page calls out, not a bug; admins edit `safe_locations` if they disagree.
- **scvfd was split (2026-12-22):** its land, THP and easement layers moved to a new atlas `land_clusters`, and the Evacuation Game's to `evac_game`. Reason: scvfd is customer-facing and had grown past the private-layer limit below.
  - **The copies are static.** Roads, creeks and the rest are snapshots in `{atlas}/imports/` and don't follow scvfd edits.
  - **Neither is in `ACTIVE_ATLASES`** or has Cognito groups, so only `scs-admin` can log in to them. Their first published versions hold starter content only; the moved layers are on staging.
  - **scvfd's deleted layers** are archived in `scvfd/staging/deleted_layers/`. Layers kept but not for customers (`circuit`, `miranda_to_kennedy*`) show in `experimental_webmap`, not `webmap`.
  - Scripts: `scripts/one_off/scvfd_split/`, a record of the move.
- **An atlas can have only about 27 private layers until #297 is fixed.** `member_routes` packs them into one 1,024-byte KeyValueStore value and publish refuses more. Scot wants no low hard limit on layers. A refused publish leaves the live site alone but lists a stray version in the catalog (#298).
- **Land-protection clusters are a one-off prototype in their own atlas, `land_clusters` (2026-12; moved out of scvfd 2026-12-22, `scripts/land_clusters/`, design doc §10.1).** Scot asked for a minimal prototype, not sustainable general code: lenses are Python functions with thresholds in dicts (no YAML), and analysis runs locally and loads static layers from `land_clusters/imports/` (`s3_geojson`, `bbox_filter: false` so edge parcels stay). There are four lenses (forest 7, riparian 8, burn/grazing, shared egress via road dominators). Each is its own `land_{lens}` + `land_{lens}_keystones` layer pair in the admin `land_webmap`, compared by toggling: Scot chose separate layers over the dropdown switcher, which was built and then removed. Eligibility is `include`/`exclude` lists (Scot's wording, not require/exclude_if). **`interest_FAKE.csv` is made-up owner interest** and is loaded into those admin layers; never present it as real. The guide and TA draft live in the internal repo (`documents/pursuits/landlegacy/`). Don't touch scvfd's `parcels` layer for this; it's mixed with addresses (#265).
- **Submitted photos wait for an admin (2026-12-23, `ingest_queue.py`, `webapp_ingest.py`).** Emailed photos and webedit uploads no longer write a delta. They are queued at `{atlas}/ingest/pending/{id}/` in the private bucket, and an atlas admin reviews them in the console's **Data → Photo Queue**. On for every atlas, no opt-out (Scot).
  - **Use** is a `use_photo` job: it copies the photo to the public photo bucket, writes the delta and refreshes the layer. Title, layer (any point layer) and location can be overridden; a photo with no location needs one set first. The feature's `ingest_id` keeps a rerun from adding it twice.
  - **Delete** and the two emails (Retry, and "wasn't geotagged") move the item to `ingest/discarded/`, which never expires; `ingest/used/` records who added what.
  - **Email goes out only when a person presses Send.** Automatic bounces once looped; don't bring them back. Nobody is notified of a waiting photo (Scot: the depth button's yellow/orange/red is enough for now; thresholds are `IQ_DEPTH`).
  - **A feature's `timestamp` is the capture time** (EXIF DateTimeOriginal, camera local time), else when it was received.
  - **Waiting photos must stay in the private bucket:** `scs-atlas-data/*/media/` is world-readable.
  - `/ingest/web_photo` is PUBLIC in `ROUTE_ROLES` only because the atlas is in the body; its handler requires a member. HEIC support is unconfirmed (#301).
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
- **Road and creek zoom bands (2026-12-16; grange, uppereelforum, bsfd):** below zoom 10 only highways and the largest creeks show, as `line-opacity` steps in the layer's `paint`; motorway, trunk and primary are all width 11. `scripts/one_off/road_creek_zoom_bands.py` applies it to another atlas, and `scripts/one_off/apply_road_creek_zoom_bands.sh ATLAS [--yes]` does the whole run (checks for hand-edited roads, picks `--secondary-is-major` when there's no highway, pushes, rebuilds roads, re-materializes; you publish). The Python step also turns on `show_user_location` on any webmap without it (`config_checks` refuses the push otherwise), and for an inlet with no `alterations` of its own (every `/create` starter) starts from the shared template's block, since an override replaces it whole. Every starter's webmap sets `show_user_location` since 2026-12-17; `/create` atlases made earlier lack it. **New atlases get the bands from their starter (2026-12-18):** shared templates `roads_banded`/`creeks_banded` (`shared_layers_config.json`) and `overture_roads_banded` (`shared_inlets_config.json`) extend `roads`/`creeks`/`overture_roads` with only the differences, because a shared template may now name another with `layer_def`/`config_def` (`config_checks.resolve_shared`, used by `atlas.py` and the checks; top-level override, `_comment` dropped). Every starter but fieldtrip uses them, and the one-off script reads its values from them, so there is one place to change the look. Existing atlases keep the plain templates until the script runs on them. A new atlas with no highway shows nothing below zoom 10; run the script with `--secondary-is-major` on it. Labels ignore the bands (#283), hence `label_minzoom: 13`; the shared width map still lacks `trunk` (#284).
  - **Hand-edited roads (2026-12-21):** the shell script stops if any roads delta, including applied ones in `deltas/roads/work/`, didn't come from `public_roads`; before this it skipped `work/` and would have called sfm, king_range, mineralkinsey and westport safe. Per-atlas rollout status: #296.
  - **scvfd has the bands without a roads rebuild:** `road_creek_zoom_bands.py --county-roads` styles by the county's `FUNCTIONAL` field (its roads have no `class`) and leaves the inlet alone, so hand edits stay. 101 from z8, collectors z10, local, private and hand-drawn z13, Unclassified z15 (Scot). Widths come from `FUNCTIONAL` too, so on scvfd's 2D maps `vector_width` (webedit's STREETTYPE choice) no longer changes a road's width; print still uses it. House numbers are the `buildings` labels, from z13 (`--label-minzoom buildings=13`).
- **Legend rows target the geometry layer for lines and polygons** (`map_style.legend_target_id`), the label layer for points. "Only rendered" queries the target id, so a label target hid lines whose labels hadn't drawn. Every page that adds `MaplibreLegendControl` must call `installLayerGroupVisibility(map)` (`templates/js/shared_utils.js`) first, so a row toggles its whole `metadata.group`; `tests/test_legend_group_visibility.py` enforces it. Other atlases pick this up on their next webmap/webedit materialize (#230). `scripts/legend_probe.py` checks a page headlessly on the box.
- **3D sky is a CSS gradient behind `#map`.** MapLibre 4.7 draws nothing above the horizon. A real `sky` needs MapLibre 5.
- **`s3_map_polygons` traces colored outlines off a GeoPDF/GeoTIFF** (`map_trace.py`; made scvfd's `thp_boundaries`, now a static import in `land_clusters`). It reads PDFs with system `osgeo.gdal` because rasterio's bundled GDAL has no PDF driver. Re-running it, like any s3 inlet, appends duplicates (#190).
- **scvfd `federated` is a static copy** of the kennedy and mineralkinsey atlas boundaries (an s3_geojson inlet), not federation; it won't follow boundary changes.
- **`easement_986_236` and `thp_haul_route` are static s3_geojson imports (2026-11-20), in the `land_clusters` atlas since 2026-12-22,** admin-only and shown only in `land_webmap` (hidden at first). Scot accepted that "admin" is still world-readable on the box (#144) because every input is public record. They come from `scripts/easement_986_236/`, a deliberately ungeneralized record of one analysis: copy and edit it for the next easement, and generalize only then. Its README holds the method and the caveats that must travel with the result. The main caveat: the deed line is shifted ~60 ft to fit the county road on courses 1–8.
- **The McKee Records of Survey are in `scripts/easement_986_236/extended/`,** same one-off style (Scot: keep it under `extended/` for now; it probably belongs elsewhere).
  - **Current: Bk 25 pp 104–108 (1970 re-filing, 2026-12-05), in `ros_25_104.py`.** It supersedes the Dec 1969 pp 32–34 pass (`ros_25_33.py`). It covers 5.9 mi of the haul route without a break: Serendipity Rd B157→B122, all of Lower Samuels Ranch Rd, and Thomas Rd A24→A1. Road A starts at PM 22 course 26's west end, so it meets the Bk 986/236 easement. `ros_25_104.py` also places Bk 25 p 53, the County's Salmon Creek Rd realignment.
  - **Placement:** four monument ties, with the misclosure spread along the courses by a compass rule generalized to the road tree (`compass_corrections`). It is not fitted to roads.
  - **Map:** it stops at Sec 13's east line (Scot). East of that line, the route is in the table and the GeoJSON only.
  - **Framing:** the map is "where to check deeds, not a survey". Mark every assumption or possible shift on it as a numbered "?" point rather than resolve it (Scot's rule).
  - **Not loaded:** the layers are not loaded into scvfd yet. `documents/development/survey-ingest.md` explores generalizing this (model extracts courses → deterministic placement → atlas spatial SQL); it is exploration only, not a plan.
- **Viewfinder (2026-12-13, branch `claude/viewfinder`, a spike): sight lines from 3D to the 2D map, URL-only, nothing stored.** The webmap's 3D link (`templates/js/viewfinder.js`) opens `../3dview/?s=` at the pin (`window.webmapPin`, set by `addLocationMarker`) standing at eye level (`stand`), else over the view centre; `v` is the observer, `w` the webmap's own `?s=` blob. In 3D (`_VIEWFINDER_JS` in `3dview.py`), R-click (or Aim, then tap) casts a ray `[bearing°, metres to the clicked point]`, O-click moves the observer, and "Show on 2D map" opens `../webmap/?s=…&vf=…`, which viewfinder.js draws out to 50 km. Share carries `vf` in both pages. In 3D a ray is draped on the terrain, not a straight line through the air. Base64 in these links is `encodeURIComponent`-ed and decoders turn a space back into `+`. Atlases get it on their next webmap and 3dview materialize.
- **Partner onboarding (2026-12-14, #324, branch `claude/onboarding`): invite links, the intake Google Form, the partner as first admin.** The superadmin page's **Generate Atlas Creation Link** (or `scripts/make_invite.py`; both use scs-admin `POST /api/onboarding/invites`; nothing is emailed) makes `_onboarding/invites/{token}.json` in the private bucket; `/create?invite=…` turns the create page into a wizard (name → sign in with Google or a new password account, then the admin is *Me* or *Someone else, by Google email* (an SCS admin driving on a call; `admin_email` on the build, applied through `atlas_users.add_google_user`, now or at their first Google sign-in, and the page ends on a Done panel with a sign-in link to send) → starting layers kit → define the area (Draw / Upload / Enter) and build → the onboarding form, which opens in a popup while the atlas builds, prefilled with the atlas name, link and partner; the page goes to the new atlas only once the popup is closed). The form is only for invites; plain `/create` and `/create_atlas` are unchanged and scs-admin only. `POST /onboarding/create/{token}` (PUBLIC, invite-gated, needs a login) checks the form's response sheet with gspread for a row whose `atlas_id_column` (on the intake form, the prefilled "Fire Atlas Link") names the slug, queues the ordinary create job, and adds the partner to `{slug}-admin` in the API request, because the worker has no Cognito IAM. One atlas and one password account per invite; an invite never reuses an existing username. Form ids and the response sheet are in `configuration/onboarding.json` (entry ids filled in for the production intake form; `require_form` is false until its response sheet is shared with the gspread service account, so for now the form is shown and prefilled but not checked). With `?invite=` the page skips `/create`'s scs-admin login gate (the wizard has its own sign-in step) and probes `/api/me` with `atlasAuthRedirect: false`.
- **Layer view (2026-12-11, `layer_view.py`): one vector layer on a basemap, rendered per request, never stored.** `GET /api/layer_view/{atlas}/{version}/{layer}` builds the ordinary webmap page (`webmap_json` with a one-layer `_layer_view` asset, `outlets.render_map_page`) and puts `<base href="/{atlas}/{version}/outlets/webmap/">` first in `<head>`, so its css/js and `../../layers/` data resolve exactly as that version's webmap does, under CloudFront's access rules. The version is in the path so Share's `pathname?s=` link comes back to the same view. Opened from the console's Dataset → View (staging) and the overlook's change list (`viewable` = public vector layers a published outlet references, so `current/` holds them; the version comes from the overlook's own URL). The route is PUBLIC in `ROUTE_ROLES`, and the handler raises it to INTERNAL unless the layer is public and the version isn't staging (`webapp_auth.require`). The style is the staging config's, even for an old version.
- **`regions` is an ordinary starter layer; `atlas.create()` writes no layer data (2026-11-21, #188).** create() used to seed `regions.geojson` with the atlas bbox, and that overwrote hand-drawn regions on every full build. Scot chose to delete the special case instead of guarding it, so other ways to seed regions stay possible. New atlases start with regions empty (`refresh_all_vector_layers`), and `/create` uploads still arrive as `create` deltas. The atlas extent lives only in `dataswale.bbox`. Leftover bbox regions are #242. Don't remove one with webedit Delete: it intersects, so it takes every region inside too (#241).
- **Config editor saves the source, never the built config (2026-12-18, `config_source.py`, `webapp_config.py`).** The `config_edit` outlet (`templates/config_editor.html`) edits `staging/atlas.geojson`: **Review changes…** runs `config_checks` and shows a normalized diff plus which layers/assets/settings changed; **Save and rebuild** needs a note and does what `atlas_config.py push --rebuild` does (write, `config_changes.log` line with the signed-in user, `config_only` rebuild) under the lock, refusing only problems the change *introduces* (the `write_source_geojson` rule) and a stale base (409, `text_hash` of the source the page loaded). It doesn't refresh layers or outlets. The old `/save_config`, which overwrote `atlas_config.json` until the next rebuild, is retired (`test_retired_routes.py`). Routes take `{swalename}` and stay out of `ROUTE_ROLES` (admin-only). The console build now also builds every `config_editor` outlet, because nothing else did and its link was a 404; starters list `config_edit` with access `admin`+`technical`. `atlas_config.py` uses `config_source` for its checks and log line. Switching Tree↔Code keeps your place (`keepPlace` in the template re-creates JSONEditor's 4-space text to map a tree path to lines and back, and does nothing if the text differs); JSONEditor has no such feature itself.
- **Vector tiles are an outlet, not a second form of a layer (2026-12-17, `outlets_vector_tiles.py`).** Scot: layers stay GeoJSON (eventually GeoParquet) as the one internal form; PMTiles is a display product. A `vector_tiles` outlet (`runs_on: box`, tippecanoe 2.79.0 built into the worker image) writes `outlets/{name}/{layer}.pmtiles` for its `in_layers`. Tuning is `default_layer_settings` in the shared template (light when zoomed out: what the zoom bands hide at a zoom isn't in that zoom's tiles) and an atlas's `layer_settings`, merged per layer.
  - **`in_outlets`** (a list on a consuming outlet) is the general way to say "this outlet reads that one at view time" — chosen over a tiles-specific key so #228 can be checked and the console/overlook's implicit outlet dependencies can move onto it later. A layer's definition says nothing about tiles: a consumer draws a layer from tiles iff a `vector_tiles` outlet it names covers it (`map_style.tiled_layers`), else GeoJSON. So webedit (no `in_outlets`) always edits real features; an admin-only untiled webmap for editing is a possible later option, not built. An atlas may have several tiles outlets; a consumer may not name two covering one layer.
  - **Checks (`config_checks.outlet_input_problems`):** inputs must exist and be a readable kind; nothing more open than its inputs (a public outlet reads only public outlets; a public tiles outlet tiles only public layers).
  - **Dagster** gets `in_outlets` as ordering edges, so `refresh_layer … cascade` rebuilds tiles. **Publish keeps each version consistent with itself:** an atlas with a tiles outlet publishes on the worker, which first rebuilds the tiles outlets downstream of layers with applied deltas since the last publish (`delta_provenance.layers_changed_since` over the private bucket's listing of `deltas/*/work/` — filenames only, and read from S3 because the archive is never hydrated into a session; `atlas_dagster.downstream_of_layers`), then publishes in a second session. Dagster's own staleness tracking needs a persistent instance we don't run.
  - **Other atlases get their own tiles outlet over their own layers** — never read `create_preview`'s (hand edits, versions; cross-atlas reading is federation). Don't tile hand-edited layers (scvfd/kennedy/gilhamhike roads) for now: staging lags edits until publish.
  - **Legend:** "Only rendered" refreshes on `moveend`, before a move's tiles load, so a webmap with a vector source also refreshes it on `idle`; /create turns "Only rendered" off.
  - **`create_preview`** (Humboldt + Mendocino bbox, not in `ACTIVE_ATLASES`): parcels/roads/creeks/buildings, all public and tiled; its `create_map` (`map_style_json` outlet) writes `style.json`, which the /create page loads into its Visibility panel. Its config lives in S3 like every atlas; built 2026-12-18 (simple starter + parcels/buildings inlets), published with tiles of 5–19 MB per layer. `atlas_config.py push --rebuild` now rebuilds even with an unchanged source, for shared-template changes. Headless checks: `scripts/create_page_probe.cjs` (the working tree's /create page against the published style, including drawing an area) and `scripts/webmap_tiles_probe.cjs <atlas> [layers]` (source types, features drawn, KB downloaded); both need `playwright-core` in some `node_modules`. grange's roads and creeks were switched 2026-12-18; edit an atlas source by inserting lines, since re-dumping the JSON reformats the whole file.
- **No poppler locally, and no Homebrew.** `scripts/pdf_tools/*.swift` reads PDFs with macOS PDFKit: text, page renders, crops and contact sheets. Run them as `swift scripts/pdf_tools/pdftext.swift FILE FIRST LAST`. The Read tool can't render PDFs past 10 pages without them.

## Cloud Migration Decisions (branch `feature/cloud-phase3-compute`, 2026-11)

The full record is in `documents/cloud_native_plan.md` (Phase 4). These are the constraints to know before touching the code:

- **One cutover for Phases 3+4, 13 atlases** (`config_checks.ACTIVE_ATLASES`). The branch stays open until then. Merging it to main *is* the cutover: the box pulls main, and CI deploys the prod API.
- **Every "started, poll it" endpoint is a job** (`atlas_jobs`): publish, `/refresh`, `/materialize_asset`, `/refresh_layer`, add/edit/delete layer. Reason: on Lambda a FastAPI background task never runs. Status lives in S3 at `{atlas}/jobs/{id}.json`, and `/job-status` returns it. Don't add `BackgroundTasks` or in-memory status dicts. **Queue every job through `webapp._submit`**, which wakes the Fargate worker for box jobs: `/create_atlas` once called `atlas_jobs.submit` directly and every create sat in `queued` (#268, fixed 2026-12-09); `test_job_endpoints.py` fails on a second direct call.
- **The render worker is ECS Fargate, scaled to zero (Phase 5b, 2026-12-04), not the box.** `runs_on: box` keeps its name but now means the `atlas-render-{env}` queue, consumed by service `atlas-worker-{env}` in cluster `atlas-{env}` (`infrastructure/cdk/render_worker.py`; image `infrastructure/worker/Dockerfile`, built by CI for each env in `WORKER_ENVS`). Queueing a job wakes it; it scales itself to 0 after 10 idle minutes; a queue alarm is the backstop. Cold start ~1.5 min. Scot rejected a warm worker because it would cost more than the box. A worker task starts with an empty `/tmp`, so code that assumed a box directory existed (e.g. `{data_root}/roles`, `DAGSTER_HOME`) must create it. Logs: the `AtlasCloud-{env}-RenderWorkerLogs…` log group. `scripts/submit_job.py` needs the repo `.venv` (boto3).
- **Changing an atlas's bbox:** it comes from the geometry in `atlas.geojson`. Edit that, `atlas_config.py push --rebuild`, then `refresh_layer mode=rebuild` each inlet-fed vector layer (drops hand edits, #200) and re-materialize the outlets. Raster inlets only leave a delta, and nothing applies it (#187). Scot wants that fixed through ordinary dataswale assets, not a script.
- **`runs_on: box`** on an asset or template sends its jobs to the render worker; everything else runs on Lambda. Anything that needs QGIS, Chromium or a function that imports `osgeo` must be `runs_on: box`; `tests/test_lazy_materializers.py` enforces it. New box-only materializer modules go in `atlas.LAZY_MATERIALIZER_MODULES`, not in eager imports.
- **Keep heavy imports out of webapp's import path** (geopandas, pandas, matplotlib, networkx, rasterio, eddies). The API Lambda's cold start is mostly module loading: 2,082 → 1,093 modules took it from 5–8 s to 3–4 s.
- **Access (task 6):** one private tier per atlas for data (`admin` aliases `internal`, retired organically); roles are capabilities checked by the API. Don't merge the consoles before cutover.
- **Auth (task 6, `atlas_auth.py`, `webapp_auth.py`):**
  - **The API never returns 403.** The distribution turns every 403 into the login page, so auth failures are 401 with `error: login_required|forbidden`.
  - **A new route is admin-only** until it's listed in `atlas_auth.ROUTE_ROLES`.
  - **`scs-admin` is admin on every atlas** (Scot's default unless he says otherwise); an SCS account needs no per-atlas groups.
  - **Webedit always requires a login.** Don't make `delta_upload` or other editing routes public.
  - **People panel (2026-12-11, `atlas_users.py`, `webapp_people.py`):** an atlas's admins add, remove and re-role its admins and members from the admin console; no super-admin step (Scot). `/people/*` stays out of `ROUTE_ROLES` so it is admin-only. Removing someone only edits that atlas's groups, never deletes the Cognito user. Password accounts get the admin's chosen password as permanent; an add never changes an existing account's password. A Google email with no Cognito user yet becomes an invite in `_people/invites.json` (private bucket), applied in `/auth/callback` only for Google identities (a password user can set their own email), followed by a token refresh so the new groups take effect at once. The last admin can't be removed or demoted. It also creates a `/create` atlas's missing groups (#261).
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
  - **A custom link needs two fields today (#280).** The Preset Views dropdown and runbook index read `webmap_url` (hand-set through `webmap_url_override`); a map click opens `URL`, which the popups treat as a photo. Scot isn't convinced three fields are needed and wants it thought through, so leave the fields alone until #280 is settled. grange's Bell Springs Road and UpperEelForum regions carry both, pointing at the `bsfd` and `uppereelforum` consoles.
- **`app_url` is `/api` on every atlas,** so pages call the API on their own origin (`config_checks.API_PATH`). The config check refuses anything else, which means `atlas_config.py push` can't send a box address to S3.
- **The CloudFront viewer function took over nginx's URL rules** (`infrastructure/cdk/functions/viewer_request.js`; node tests in `viewer_request.test.mjs`).
  - **What it covers:** old `{atlas}.fireatlas.org` hosts, `/identify_as_scs`, the landing page, bare `/{atlas}`, `CURRENT`→`current`, `html`→`console`, and directory index pages. A directory URL without its trailing slash gets a 301 to the slashed form (as nginx did), because served in place its relative links resolve one level too high (2026-12-09).
  - **New paths:** a new top-level path that isn't an atlas must be added to its `RESERVED` list.
  - **Function name:** it keeps the name `atlas-directory-index-{env}` so CloudFormation updates it in place.
  - **Also:** `/create` → `local/create/index.html`, `/usage` → `/api/usage/index.html`, `/favicon.ico` and `/apple-touch-icon.png` → `/local/…` (the site icon, drawn by `scripts/make_favicon.py`, published by `publish_site_assets.py`; 2026-12-09). Pages carry no `<link rel="icon">` on purpose (Scot): the root fallback covers every outlet without a re-materialize. Node tests: `node --test infrastructure/cdk/functions/*.test.mjs` (a bare directory argument doesn't work).
- **The API must never redirect** (`redirect_slashes=False`; don't add routes ending in `/`). Behind the function URL a request's trailing slash arrives stripped, and any redirect the app builds is absolute to the function URL's own host, which strands the browser on `not_via_cloudfront`. Found via `/usage` on staging, 2026-11-28.
- **`/create` is a `create_atlas` job, always on the box** (`python/atlas_create.py`).
  - **Request vs job:** the request does the quick checks; the runner re-checks that the name is free, because two creates seconds apart both pass the request's check.
  - **Uploads:** an uploaded boundary is stored beside the job at `{slug}/jobs/{id}.boundary.geojson`.
  - **The page:** a site asset (`local/create/index.html`) that calls `/api` and polls `/job-status`.
  - **Login first (2026-12-16):** the page checks `/api/me` on load, sends a logged-out visitor to the login (`next=/create`), and tells a non-scs-admin account it can't create. `shared_utils.js` wraps `fetch` and sends the page to the login on any `login_required` 401, which threw away a filled-in form at submit; a call that handles its own 401 passes `atlasAuthRedirect: false` (the `create_atlas` POST does). The starter picker is a modal listing each starter's layer names (`/create-starters` returns `layers`).
  - **First publish (2026-12-18):** the `create_atlas` job publishes a first version after the create (`atlas_job_runners.run_create_atlas`, a second session, because publish promotes what the create's session wrote back), so `current/` exists and the console's public links work at once. A failed publish leaves the atlas made and says so in the progress.
  - **SES:** the address is registered only when `ATLAS_ENV=prod` and the creator is logged in. This is the gate for anonymous creates, which Scot may allow later.
  - **`port: 9000`:** stays in new atlases only because `build_atlas_from_geojson` requires the key.
- **Job runners are `(job, report)`.** `report(message)` appends to the job status's `progress`, and a rerun resets it. Every runner takes it; only create reports so far.
- **Email Lambda posts to the cloud API** (flipped at cutover: `webapp_url` is `https://fireatlas.org/api`, `image_by_reference=True` in `infrastructure/cdk/app.py`).
  - **Token:** it reads `x-atlas-service-token` from `atlas/service-token-{env}` at runtime.
  - **Large photos:** with `IMAGE_BY_REFERENCE=1`, it stages the photo in `atlas-ingress/images/` (not the watched `incoming/`) and sends the key, because a function URL takes at most 6 MB. `/ingest/email_photo` reads only `images/{email}/{file}`.
  - **Rehearsing:** `scripts/rehearse_email_photo.py` runs the handler locally against any API, with no SES.
- **Log-in/log-out link: console only** (Scot, 2026-11-28; not the webmap). `/local/js/auth_link.js` fills `<a data-auth-link>` from `/api/me`. **The console outlet renders `templates/console_new.html`;** `console.html` is the retired html console's template. Edit the former.
- **Usage report after cutover** (`usage_report.py --source cloudfront`), run hourly at minute 27 as an ECS scheduled task from the worker image (the box cron `infrastructure/cron/fireatlas-usage-cloud` is retired).
  - **Raw logs:** CloudFront logs go to `scs-atlas-logs-{env}`, cookies included, and expire after 30 days (Scot) because they hold session and signed cookies.
  - **Cleaned logs:** they keep only `fa_owner` and live under `usage/logs/` in the private bucket for 400 days.
  - **Serving:** the report is served at `/api/usage/` for `scs-admin`.
- **The render worker needs `HOME`** (the worker image sets `HOME=/root`); without it every DuckDB inlet fails. **Overpass refuses generic User-Agents** (406), so `fetch_osm` sends `stewardship-atlas/1.0`. An Overpass `template` must not contain its own `out`: the library appends one, and two return every feature twice (2026-12-16). Both fixes reach prod with the cutover; Scot chose to wait, and the plan doc's cutover sequence has the checks.
- **Superadmin page (2026-12-16, `superadmin.py`, `templates/superadmin.html`): deployment-wide, for SCS developers and operators, not any one atlas.** `/superadmin` → 302 `/api/superadmin` (viewer function). Like `/usage`, its routes name no atlas and stay out of `ROUTE_ROLES`, so only `scs-admin` loads them; no new bucket or CloudFront behavior. The right panel lists every atlas (a private-bucket prefix with `staging/atlas.geojson`) from `GET /api/superadmin/atlases`, with its `current.json` version; the sidebar links Create Atlas, Generate Atlas Creation Link and Help. Each non-active atlas has a red **Delete** (`atlas_delete.py`, type-the-name confirmation), in two steps since 2026-12-18. **Delete** (`POST …/{atlas}/delete`, `soft_delete`) takes it offline and keeps its data: it removes `{atlas}/` from the outlets bucket, rebuilds the site catalog without it, and writes `{atlas}/deleted.json` (who, when) in the private bucket; the private tree is untouched, the page lists it as deleted (last), `/publish` refuses it, and its name stays taken. STAC has no deleted state, hence the marker. **Restore** (`…/restore`) removes the marker; publishing puts it back online. **Delete permanently** (`…/purge`, `delete_atlas`), only for a deleted atlas, removes everything under `{atlas}/` in both buckets and its People invites, the marker last so a stopped pass resumes. Both deletes run in 40-second passes the page repeats. After a permanent delete the undo is the buckets' noncurrent versions (private 365 d, outlets 90 d). Every live atlas also has **Refresh** (`POST …/{atlas}/refresh`, a lambda `refresh_console` job, `run_refresh_console`): rebuild the console, then publish, so the public console and the atlas's and site's STAC catalogs pick up new outlets and versions. It publishes whatever is in staging. A console lists the versions that existed when it was built, so the one it is published in isn't in its list (the badge reads the current version live). Delete refuses `ACTIVE_ATLASES` and a held lease, and leaves Cognito groups, the SES address and git configs; the API can't invalidate CloudFront, so cached pages linger. The path parameter is `atlas`, not `swalename`, so an atlas's own admins can't call it. A browser refused on `/superadmin` or `/usage` gets the login page as a 401 (`webapp_auth.wants_login_page`); data calls stay JSON.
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

**Every vector delta is a FeatureCollection of Features (2026-12-16).** `/delta_upload` wraps a single Feature or bare geometry (as `/create` accepts) with `geojson_import.as_features` and refuses anything else with a 400 before storing; it once stored an uploaded Feature as-is, and every later refresh of that layer failed with `KeyError 'features'`. `apply_deltas` moves a delta it can't read to `deltas/{layer}/rejected/` (an archive dir: written back, never hydrated) and logs an error, instead of failing the layer.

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

### The Box (retired 2026-12-04)

The EC2 box (`i-088b520a5a06d51ac`, us-west-1, `ubuntu@54.241.152.98`) no longer serves anything or runs jobs: nginx, the `:9000` API, both workers and the usage cron are off. Scot keeps it for now as a general Unix machine and will decide later whether to stop or delete it; don't stop it without asking. Its EBS volume holds the pre-migration history (DLM snapshots, `AtlasBackup`). Box-era operating notes (screen sessions, uvicorn restarts, certbot) are in git history of this file before 2026-12-04.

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

1. **Edit locally**, run `python/tests` locally (only import-light modules run; most need the image's dependencies).
2. **Commit and push** to the branch and to `main` (`git push origin HEAD HEAD:main`). A push touching `python/`, `infrastructure/` or the worker paths deploys **prod** via CI; dispatch staging with `gh workflow run deploy-cloud.yml --ref main -f env_name=staging`. **Staging is not deployed by a push**, so it drifts behind prod; redeploy it before testing a change there. Only `main` can deploy (OIDC trust), so a branch can't get a staging pass before merging (#271).
3. **Exercise it on staging** without a login: `.venv/bin/python3 scripts/submit_job.py --env staging <atlas> <kind> k=v… [target=box]`, or log in at the staging CloudFront domain.
4. **Config edits** go through `scripts/atlas_config.py pull|check|push` (the source is `{atlas}/staging/atlas.geojson` in S3). A change to a `shared_*.json` template reaches an existing atlas only after `push --rebuild`.
5. **List the atlases** with `.venv/bin/python3 scripts/list_atlases.py` (`--published`, `--active`, `--env staging`): one name per line, the same list as `/superadmin`. `ACTIVE_ATLASES` is a hand-kept subset that `/create` doesn't update.

System overview: `documents/architecture.md`. Logs are in CloudWatch (API, jobs and email Lambdas; the worker's `AtlasCloud-{env}-RenderWorkerLogs…` group).

### Web API Key Endpoints

All are under `/api` on the site (`https://fireatlas.org/api/...`); `atlas_auth.ROUTE_ROLES` sets who may call each.

| Endpoint | Purpose |
|----------|---------|
| `POST /delta_upload/{swalename}` | Store a delta; auto-applies (cheap layer refresh, no cascade) unless `apply: false` in payload |
| `GET /refresh?swale={name}&asset={name}` | Re-materialize a single asset |
| `GET /refresh_layer?swale={name}&layer={name}&mode=update\|rebuild&cascade=true\|false` | Layer refresh with Dagster-ordered cascade; a job |
| `GET /publish?swale={name}` | Publish: promotes the staging catalog, serves the version at `{version}/` and `current/`; a job |
| `GET /job-status?swale={name}&id={id}` | Poll any job's status and progress lines |
| `GET/POST /config_source/{swalename}[/check\|/save]` | Config editor: read, check, save the source `atlas.geojson` (rebuilds `atlas_config.json`) |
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

Pipeline: `scvfd@fireatlas.org` → SES → S3 `atlas-ingress/incoming/` → Lambda `atlas-email-photo-handler` → POST `/ingest/email_photo` for each photo → the atlas's photo queue → an admin presses Use → delta written, layer refreshed

### Subject and Body Format

The whole subject is the feature title (`email_inlet.parse_subject`). The layer comes from the **body**: a `layer: <name>` (or `layer=<name>`) line, or a first line that is just a layer name; other `field: value` lines set editable columns (`email_inlet.parse_body`). No layer, or an unknown one, falls back to `email_photo_default_layer` in the atlas GeoJSON (default `processing_sites`).

### Authorized Senders

**Anyone can submit** — `/ingest/email_photo` has no sender check (since 8f303be). `admin_emails` no longer gates email ingest; it still controls spreadsheet sharing. Per-purpose sender auth is #61 (and the field split #98).

### GPS Requirement

A photo without GPS is queued like any other; an admin sets its location or emails the sender. Several photos in one email are queued separately (images under 30 KB beside a real photo are taken for signature logos).

To verify GPS before sending: open photo in iOS Photos → swipe up → if a map thumbnail appears, GPS is present. iOS: Settings → Privacy → Location Services → Camera → While Using.

### SES Status

Production access is granted in us-east-1 (checked 2026-12-23), so mail can go to any address. The API's role may only `ses:SendEmail` as `fireatlas.org`.

### Operational Scripts

- `scripts/trace_email.py` — trace recent invocations through SES/S3/Lambda/webapp
- `scripts/reprocess_email.py --list` — show emails stuck in ingress bucket
- `scripts/reprocess_email.py --inspect <key>` — show sender, subject, GPS status
- `scripts/reprocess_email.py <key>` — retrigger Lambda by copying S3 object with metadata change
- `scripts/ingest_s3_photos.py <atlas> s3://bucket/prefix/` — batch-ingest geotagged photos from an S3 directory; accepts `s3://bucket/path/to/batch.zip` to process a zip directly (images are extracted in-memory and uploaded to `scs-atlas-data`)

Issues #70 (combine trace/reprocess) and #71 (unified logging, re-enable bounces) cover planned improvements.

### SES Auto-Registration

`/create` appends `{slug}@fireatlas.org` to the `atlas-email-inlet` receipt rule set as a step of the `create_atlas` job (`atlas_create.register_email_address`, run by the Fargate render worker), taken only on prod for a logged-in creator. The worker's task role has `ses:DescribeReceiptRuleSet` + `ses:UpdateReceiptRule` (`render_worker.py`).

**Don't let a CDK deploy touch the receipt rule's recipients.** CDK lists 1 recipient; the live rule has 29, added by `/create`. A deploy that rewrites the rule drops email for the rest (#259). `/create` atlases also get no Cognito groups until a CDK deploy (#261).

### Technical Console Log

`/log/{swalename}` endpoint queries CloudWatch for recent Lambda invocations. Technical console fetches this live on page load. Implemented in `python/atlas_logs.py`.

## Usage Report (fireatlas.org/api/usage/)

Hourly GoAccess report of real visitors. Since cutover it reads CloudFront's logs (`usage_report.py --source cloudfront`), run hourly by an ECS scheduled task; see the "Usage report after cutover" bullet above. The box's nginx-log version (2026-10-16 to cutover) is retired.

- **SCS exclusion:** visit `https://fireatlas.org/identify_as_scs` once per browser/phone (sets `fa_owner=1` on `.fireatlas.org` for 10 years). The fixed-address list was `/etc/fireatlas/usage_exclude_ips` on the box, **not** in the repo, which is public. The Fargate task has no such file, so fixed addresses aren't excluded any more (simplification review A3).
- **Scanners:** any address that requests an exploit-probe path (`PROBE_RE`) is dropped entirely — that is ~80% of raw traffic.
- **QR codes:** print URLs with `?src=<tag>`; `index.html` tallies them. QR scans carry no referrer, so untagged codes are indistinguishable from typed URLs.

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

The cloud's roles are defined in CDK: the API and jobs Lambdas and the worker task role in `atlas_cloud_stack.py` / `render_worker.py`, CI's in `github_oidc_stack.py`. Box-era, for reference: EC2 role (`atlas-webapp-ec2-role` / `atlas-webapp-instance-profile`, attached to i-088b520a5a06d51ac us-west-1):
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

The serverless substrate from `documents/cloud_native_plan.md`. Customer-facing since the cutover (2026-12-02); see `documents/architecture.md` for the whole system. Runbook and per-stack detail: `infrastructure/cdk/README.md`.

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

**There is no per-atlas switch.** Every publish writes to S3. A `cloud` block in an atlas config is optional and only overrides the bucket or distribution (`atlas_store.cloud_settings`); otherwise they come from `ATLAS_OUTLETS_BUCKET` and `ATLAS_DISTRIBUTION_ID`, then the code defaults.

**An outlet's `access` alone decides whether publish copies it to the public bucket** (2026-12-16, `atlas_store.publishable_outlets`): it must declare `access` and include `public`. An outlet that declares nothing isn't published, which is what keeps `sqldb` (every layer, admin ones included) private. The per-atlas `cloud.outlets` allowlist is gone and ignored if present. Reason: once a missing `access` failed closed (#175) it was redundant, and `/create` atlases without one silently published nothing. Two limits: web pages can't leak a private layer's data, because the mirror checks each layer's own access, but **a PDF draws its layers into the file**, so publish warns when a public PDF lists a non-public layer. Don't extend that check or make it refuse: Scot doubts a PDF-specific check is the right approach, and the general rule is to be settled in #228. A public `webmap` or `3dview` that lists a non-public layer fails `config_checks`.

**One outlet directory can hold more than one access tier.** `html` and `console` generate *all four* role variants (`public/`, `internal/`, `admin/`, `technical/`) into a single outlet directory, so the outlet's `access` field reads as public on the strength of its public variant while the same directory also holds the admin console — whose HTML spells out the mutating API surface. `atlas_store.PROTECTED_OUTLET_SUBDIRS` prunes those subdirectories at the first path segment. Found the hard way: kennedy's first publish put `html/admin/`, `html/internal/`, `html/technical/` and `console/admin/` on CloudFront unauthenticated.

**`bake_data: true`** on a webmap asset makes it copy its `in_layers` into the outlet's own `data/` dir and emit `data/{layer}.geojson` URLs, instead of pointing at `../../layers/`. Required before an outlet can be served standalone — otherwise publishing the outlet means publishing the whole raw layer tree. Only layers in `in_layers` are copied, which is what makes it fail-closed.

**Gotchas:**
- **Directory URLs need a CloudFront Function.** `default_root_object` only covers the distribution root, and an S3 origin behind OAC does no directory indexing — so `/kennedy/current/outlets/webmap/` 403s without the `atlas-directory-index-prod` viewer-request function that appends `index.html`.
- **The local `CURRENT ->` symlink is deliberately untouched.** The box serves from it and `reset_staging()` asserts `is_symlink()`. S3 gets a separate `{atlas}/current.json` pointer object instead.
- **Publish never fails on a failed S3 push** — `publish_public_outlets` logs and returns `{'status': 'error'}`. Check the publish log; a silent stale CloudFront copy is the failure mode.
- **`ListBucket` matters as much as the writes.** Pruning stale keys is what keeps `current/` a true mirror rather than an accumulating pile of removed layers.

### Backups

**Since cutover the source of truth is S3.** `scs-atlas-private-{env}` (staging, configs, archives) is versioned, and noncurrent versions are kept 365 days, so a bad write or wipe can be rolled back object by object. `scs-atlas-outlets-prod` is versioned with 90-day noncurrent expiry. **`scs-atlas-data` (field photos, COGs) is not versioned**, so a deleted photo is gone (simplification review B4).

The box's EBS volume `vol-09ea03f2f799ff5c6` still holds the pre-migration history (published versions before seeding, `work/` archives), snapshotted daily:

- `AtlasBackup` stack (**us-west-1**, with the volume — the cloud substrate is us-east-1) runs a DLM policy: daily retained 14, weekly retained 8. It targets the tag **`Backup=atlas-daily`** on the volume, not a hardcoded id, so a new volume is covered by tagging it.
- **`scs-atlas-outlets-prod` is versioned** (90-day noncurrent expiry). This matters because publish *mirrors*: stale-key pruning deletes keys the new plan omits, so a publish following a bad wipe on the box would propagate the wipe. Versioning is what makes the published copy a replica rather than a mirror.

### Phase 2 Notes

**`console` has no root `index.html`** — all four role variants are subdirectories, so the public entry point is `console/public/`. Checking `console/` always 403s.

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

## Webapp Gotchas

- **`apiurl` vs `base_url`**: `base_url` includes the path (`fireatlas.org/scvfd`). Pass `apiurl` (from `app_url`, always `/api`) separately to templates.
- **Stale `atlas_config.json`**: it's a build artifact in S3 beside `atlas.geojson`; it's stale if `config_only` hasn't been re-run after a source change (`scripts/atlas_config.py push --rebuild`).
- **CDK security changes**: need `--require-approval broadening` flag.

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

Automatic bounces are gone; an admin emails the sender from the Photo Queue instead (`ingest_queue.email_sender`).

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

# Normally done by /create (a create_atlas job). By hand, inside a workspace:
config = atlas.create(
    feature_collection=gj,
    data_root=workspace_root,
    layers_path="configuration/myatlas_layers.json",
    assets_path="configuration/myatlas_assets.json",
    shared_dir=shared_dir
)
```

`atlas.create_config()` does `config.update(props)` for all GeoJSON feature properties — any new field in `{atlas}.geojson` flows into `atlas_config.json` automatically. Edit the GeoJSON, then `build_atlas.py config_only` — never edit `atlas_config.json` directly.

### Materializing Assets

```python
import atlas
import json

import atlas_session
with atlas_session.open_session("myatlas", purpose="materialize by hand") as session:
    atlas.materialize(session.config, "dem")            # inlet
    atlas.materialize(session.config, "gdal_contours")  # eddy
    atlas.materialize(session.config, "webmap")         # outlet
# Or as the console would, on the right compute: scripts/submit_job.py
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
| `vector_tiles` | PMTiles per `in_layers` layer (tippecanoe, `runs_on: box`); consumers opt in with `in_outlets` |
| `map_style_json` | A map's style as `style.json` for a page outside the atlas (the /create map) |
| `overlook` | Public progress page (`overlook.py`): headline numbers, changes since the last release (from delta provenance), field photos, products table. Materialize last, after the outlets it reports on. A live, controls-free copy of the public webmap (`?embed=1`) sits at the top: set `map_view` on the asset to a webmap URL (a tour link pastes as-is), unset = the webmap's default view. Only public layers; derived GeoJSON is property-allowlisted. Spike, kennedy only — `documents/development/homepage_design.md` |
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

**Layout**: each atlas's tree (`staging/` with `atlas.geojson`, `atlas_config.json`, `layers/`, `deltas/`, `outlets/`) lives in S3, and compute sees it on local disk inside a session. There are no `CURRENT`, `local` or `app` symlinks any more: versions are STAC catalogs served at `{atlas}/current/` and `{atlas}/{version}/`, shared data is fetched from `shared/` on demand, and code is in the container images. Details and diagrams: `documents/architecture.md`.

**Deployment model**: no servers. API and light jobs on Lambda, heavy jobs on a Fargate worker that scales to zero, static outlets on S3 behind CloudFront (cutover 2026-12-02, Phase 5b 2026-12-04).

**Logistics eddy**: Exists as a notebook only — not yet a proper eddy in `eddies.py`. Fuel reduction/biochar logistics modeling; commercially interesting.

**Dagster history**: Originally orchestrated with Dagster. The uniform asset method signature and `asset_methods` dict are intentional Dagster scaffolding — preserve this pattern. Old integration code at `Salmon-Creek-Systems/internal`, `python/atlas_dagster.py`. When restored, Dagster coexists with notebooks and the web console — it handles recurring maintenance and dependency-driven orchestration. Today Dagster runs only in-process, ordering `refresh_layer` cascades inside a session; no UI or scheduler is deployed (simplification review A9).

## Commands

### Run tests (locally, no QGIS required)
```bash
cd python
python -m pytest tests/            # all tests
python -m pytest tests/test_foo.py # single file
```
Use `../.venv/bin/python3 -m pytest`. The `.venv` is Python 3.9, so **webapp tests can't import locally** (`webapp.py` needs 3.10+ syntax). On 2026-12-09 they were run from a scratch copy on the box (Python 3.10, fastapi 0.115.7), then deleted; CI running them is #264. `scripts/publish_site_assets.py` needs `Markdown` in the `.venv` (installed 2026-12-09). It also publishes `templates/js/shared_utils.js`, which `/create` loads from `/local/js/`, so run it after editing that file.

### End-to-end tests
`tests/test_kennedy_e2e.py` targets the box (htpasswd logins, `:9000`) and needs porting to Cognito and `/api` (#263). For now, check deploys with the smoke tests in `documents/developers_guide.md` ("Manual Smoke Tests") and `scripts/submit_job.py` on staging.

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

The symlinks (`local/`, `CURRENT/`, `app/`) are gone, but a session workspace starts empty, so code that assumed a box directory existed (e.g. `{data_root}/roles`, `/etc/fireatlas/...`) fails in Lambda or on the worker. Paths come from `versioning.atlas_path()` over `config['data_root']`; shared data from `atlas_shared.py`. When debugging a missing file, check what the session hydrated (`asset_inputs.py` for the jobs Lambda).

### Config File Manipulation

Atlas configs are built dynamically. The actual runtime config (`atlas_config.json`) may look different from the template files. Use `atlas.create_config()` to inspect. Read the live config with `scripts/atlas_config.py pull` or from `{atlas}/staging/atlas_config.json` in the private bucket — the repo's files are not what the code runs from.

### QGIS Environment

QGIS Python bindings must be installed at system level (not virtualenv). Requires specific environment variables. `qgis_init()` in `outlets_qgis.py` handles initialization.

### Local vs Remote Paths

Code builds every path from `config['data_root']`, which a session points at its workspace. For local development, open a session (needs the `atlas` profile and the full requirements), or test import-light modules with fixtures.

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
