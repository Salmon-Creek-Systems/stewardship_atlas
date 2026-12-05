# Handoff: stewardship_atlas-20261205-1205-land-clusters

- Repo / branch / HEAD: stewardship_atlas, `main`. Land-clusters code is fd08297 + 1d9815e (on origin/main); this handoff commit follows. The work happened in the `sa_cloud` worktree, which Scot is removing after the session.
- Session: 2026-12-04/05, land-protection neighbor-clustering prototype on scvfd (ISF / NCRP TA)

## Where things stand
- **Live on prod scvfd (staging, admin):** `https://fireatlas.org/scvfd/staging/outlets/land_webmap/`. It has four lens layer pairs (`land_forest`, `land_riparian`, `land_burn`, `land_egress`, each with `_keystones`), plus `land_parcels` (shared attributes, outline only), `protected_areas` (CPAD + CCED) and `canopy_cover` (NLCD TCC 2021 COG). Forest starts visible; the others start hidden.
- **Code:** `scripts/land_clusters/` (build_graph → lenses → run; README has the full run and load steps). Tests: `python/tests/test_land_clusters.py` (16) and `test_vector_inlets.TestS3GeojsonBboxFilter`. Run them with `.venv/bin/python3 -m unittest`.
- **Design:** `documents/development/atlas-clustering-design.md` §10.1 is current; §5.1 uses include/exclude.
- **Platform change shipped:** `s3_geojson` accepts `bbox_filter: false` (deployed to prod).
- **Not yet done:** Scot hasn't looked at the map. No browser check was made, only the generated style JSON.

## Next step
Scot looks at the keystones in `land_webmap` (his stated interest), then tune from what he sees. Likely candidates:
- **Forest gap keystones are noisy** (58 forest keystones in total): any non-member touching two clusters counts. Option: require the gap parcel to be nearly eligible or declined.
- **Egress exits:** any road reaching the bbox edge is an exit, so a private road leaving the bbox looks like a second way out.
- **Re-run after edits:** `run.py`, upload to `scvfd/imports/`, `refresh_layer … mode=rebuild` per layer, `materialize asset=land_webmap` (README).

## Open questions for Scot
1. **Gap keystones:** keep all, or narrow them (see above)?
2. **Algorithms:** he wasn't offered a separate chance to write the corridor or keystone pieces this round; he didn't take the dominator one. Keep offering.
3. **Next lenses:** basin-scale (needs HUC12), community forest, carbon aggregation, or tuning the four?

## Decisions this session
- **Scope:** minimal prototype, not general code. Lenses are Python with param dicts; static layers load from `scvfd/imports/`.
- **Separate layer per lens** (Scot), for comparison, instead of the dropdown switcher, which was built and then removed.
- **Wording:** include/exclude, not require/exclude_if (Scot).
- **Pilot:** scvfd. Protected land is coarse but real (CPAD/CCED). Canopy comes from NLCD TCC and is its own layer (Scot: "interesting anyhow"). NHD perennial stands in for fish habitat.
- **Interest:** `interest_FAKE.csv` was written after the first GIS-only run to create choke points. Scot will make sure nobody takes it as real.
- **Parcels:** scvfd's `parcels` layer is left alone; it serves as the address source (#265).
- **Access:** admin-only `land_webmap` is fine for Scot and Tim; on the cloud, "admin" means anyone with an scvfd login (#228).
- **Score display:** opacity is the cluster score band (High/Medium/Low by rank within the lens). Big forest components are split by Louvain over 30 parcels.

## Issues filed / relevant
- #265 scvfd parcels layer mixes assessor polygons with Overture addresses
- #266 test_local_ogr fails on main (stale arg index)
- #267 Config rebuild needs the full Python stack on the laptop
- #187 nothing applies raster inlet deltas (hit with canopy_cover; applied by hand in a local session)
- #228 outlet access = most restrictive of its inputs

## Gotchas
- `atlas_config.py push --rebuild` needs the full requirements in `.venv` (now installed; #267). The pull/edit loop reflows the hand formatting: splice new entries into the text instead of `json.dump`.
- The `s3_geojson` inlet drops polygons centred outside the bbox unless `bbox_filter: false`.
- A raster inlet (`s3_geotiff`) writes a delta only. Apply it with `dataswale_geojson.refresh_raster_layer` in a session (`ATLAS_WORKSPACE_ROOT` must be set), then run `tiff_to_cog` with `target=box`.
- The scvfd roads `name` field is junk ('DR', '17'). Use `FULLRDNAME`; 'PRIVATE DR' and 'UNN*' are placeholders.
- Pushing to `main` deploys prod. The auto-mode classifier blocks it unless Scot has OK'd it in the conversation.

## Verify state on pickup
```bash
cd ~/projects/work/scs/stewardship_atlas && git log --oneline origin/main | grep -m2 -i "land"
git worktree list            # sa_cloud should be gone
aws s3 ls s3://scs-atlas-private-prod/scvfd/staging/outlets/land_webmap/ --profile atlas
cd python && ../.venv/bin/python3 -m unittest tests.test_land_clusters
```
