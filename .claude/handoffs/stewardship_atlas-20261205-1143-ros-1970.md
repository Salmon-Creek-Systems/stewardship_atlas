# Handoff: stewardship_atlas-20261205-1143-ros-1970

- Repo / branch / HEAD: stewardship_atlas / main / 1d9815e (+ this wrapup commit), pushed.
- **Uncommitted on purpose** (since 2026-12-04, Scot: "let's wait"):
  - `scripts/easement_986_236/extended/`, which now also holds the 2026-12-05 work
  - `documents/development/survey-ingest.md`
  - `python/tests/test_easement_traverse.py` (TestRos2533*, TestRos25104*, TestRos2553)
- Session: 2026-12-05. Two more neighbor-supplied surveys: Bk 25 pp 104–108 (McKee 1970 re-filing)
  and Bk 25 p 53 (County, Salmon Creek Rd). Added to `extended/` and compared with the haul route.

## Where things stand
- **Write-up:** the 2026-12-05 section at the top of `scripts/easement_986_236/extended/README.md`.
- **Files moved:** `extended2/` was merged into `extended/` (PDFs as given; one filename has a trailing space).
- **Transcription:** 401 courses in `ros_25_104_courses.csv`. They match the 1969 transcription on
  every overlapping course except B98–103, which were re-run in 1970. Sheet 1 also matches `025rs032.pdf`.
- **Placement:** `ros_25_104.py` uses 4 monument ties.
  - Misclosures from the Road A tie alone: 37, 37 and 88 ft (~1:400).
  - Final placement: the compass rule generalized to the road tree (`compass_corrections`), with
    a rigid fit as a check. A, B and D land a median 17–25 ft from the county road.
- **Coverage:** 5.9 mi continuous: Serendipity B157→B122, all of Lower Samuels Ranch Rd
  (D63→D1, A45→A25), and Thomas Rd A24→A1.
  - Road A starts at the west end of PM 22 course 26, where the Bk 986/236 easement ends.
  - Bk 25 p 53 adds 960 ft of Salmon Creek Rd.
  - In all, 53% of the 13.1-mi route is described by a record.
- **Parcels:** 34 assessor parcels in the right-of-way.
- **Map:** `output/ros_25_104_map.{png,html}`, with a sidebar. It stops at Sec 13's east line (Scot).
- **Tests:** 22/22 pass.

## Next step
Wait for Scot's answer to the last question (below). If yes, in `ros_25_104.py`:
1. Give PM 22 its own 60-ft translucent band. Today the `row` layer in r33's MAP_JS covers only
   `survey*` kinds.
2. Add 2–3 zoomed insets so the 70-ft and 60-ft bands read on the PNG. At the full map's
   ~18 ft/px, 70 ft is ~4 px. Candidate spots: around A1 (the easement meets Road A) and one
   Serendipity / Lower Samuels stretch.

## Open questions for Scot
1. **Insets + easement band:** do both? Which spots?
2. **Commit:** when to commit the uncommitted paths above.
3. **Atlas layer:** load `extended/output/ros_25_104.geojson` into scvfd? Confirm the post-cutover
   load path first (the old ATLAS_STEPS hit :9000).
4. **Parcel table:** it still lists the 3 Salmon Creek parcels that are now off the map. Keep or drop?
5. **Unfiled candidates carried from 12-04** (Scot declined then):
   - load the survey layers post-cutover;
   - `easement_986_236.py` ROADS_URL returns a login page;
   - a survey-ingest spike.

## Decisions this session
- Bk 25 p 53 is included. Claude first suggested leaving it out because it is in a different
  range (R3E), and was wrong: the route runs Salmon Creek Rd through that section. Scot asked why.
- Transcribe everything (all roads A–J), not only the route roads (Scot).
- Main branch, new script rather than extending `ros_25_33.py` (Scot).
- Claude implemented the adjustment (Scot: "go ahead"). Compass-rule placement is the one used,
  because it honors all four found monuments and isn't fitted to roads.
- **Readings decided by road fit**, each a "?" point:

  | Reading | Chosen | Alternative |
  |---|---|---|
  | Road C junction | end of B41 (22 ft) | end of B40 (114 ft) |
  | H1 bearing | N 52° W, as drawn (44 ft) | N 52° E, as printed (111 ft) |

  The CSV keeps the printed bearing; `H1_BEARING` overrides it in code.
- The map stops at the east line of Sec 13 (Scot); the rest stays in the table and the GeoJSON.

## Issues filed / relevant
None filed this session.

## Gotchas
- **NAIP size cap:** the ImageServer refuses >4000 px. ez's `naip()` asks for 2× the window, so
  maps over 2000 px wide need `naipCapped`.
- **Leaflet fitBounds:** with integer zoom it can leave the map half-empty; use `zoomSnap:0.1`. Fit to
  parcels too, not only lines, or edge parcels get cut.
- **Python 3.9 locally:** no walrus in a comprehension's iterable.
- **zsh:** doesn't word-split `$VAR` commands; use a function.
- **Pull first:** the repo was 4 commits behind at wrapup (another machine). `git pull --rebase --autostash` was clean.
- **PLSS lookups:** BLM qq keys collide across ranges (R2E 04 vs R3E 04). Key them by FRSTDIVID[:15].

## Verify state on pickup
- `git log -1 --oneline` shows the wrapup commit. `git status --short` shows the 3 uncommitted paths.
- `cd python && python3 -m pytest tests/test_easement_traverse.py -q` → 22 passed.
- `ls scripts/easement_986_236/extended/output/` lists the ros_25_104 map png/html and geojson.
- To rerun: fetch data per README "Running it" (widened PLSS queries), then
  `python3 scripts/easement_986_236/extended/ros_25_104.py $D $D/out` (~40 s).
