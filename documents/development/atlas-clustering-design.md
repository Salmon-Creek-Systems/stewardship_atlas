# Stewardship Atlas: Neighborhood Clustering Layer

*Design document, draft 1, December 3, 2026*

## 1. Summary

This layer finds groups of neighboring parcels that would do well applying together for a conservation option, a grant or a management program. Examples include a block of owners along one creek who could pursue a joint easement, or every household that depends on one failing private road to evacuate.

The approach:

1. **Build one shared graph** of parcels and the features they share (creek reaches, basins, road segments, exits, protected land, facilities). Edges carry raw facts such as frontage length. This expensive geospatial step runs once and reruns only when source data changes.
2. **Define lenses.** A lens is a cheap, declarative rule set for one purpose: which parcels qualify, how each is scored, which edge types count, and what a valid cluster looks like. Most lenses come from rows of the land protection guide; others cover fire, roads and water.
3. **Run each lens over the graph** to produce candidate clusters. Clusters may overlap across lenses, and many parcels belong to no cluster. This is not a partition.
4. **Score, explain and rank clusters.** Each cluster carries a plain-language reason ("these seven parcels share 2.1 miles of North Fork frontage and border BLM") and a score modeled on how funders rank projects.
5. **Find keystones.** These are the parcels, or road segments, whose participation decides whether a cluster works. They form the organization's outreach list.
6. **Update and rerun.** Owner willingness and field surveys are added over time as sourced, dated node properties. Lenses rerun, so clusters strengthen or dissolve as conversations happen, and planners can run what-if scenarios.
7. **Publish through Atlas outlets at different access levels.** The public outlet shows anonymous clusters and reasons. Internal outlets add keystones and scenarios. Admin outlets add owner names and willingness.

The goal is to turn "it would be good if neighbors worked together" into a short, reasoned list of real people to talk to first.

## 2. Background and motivation

### 2.1 The land protection guide

This work follows from a guide written for rural landowners in Humboldt and Mendocino counties: *Protecting Rural Land Beyond Your Ownership*. The guide's markdown source lives in the `internal` repo at `documents/pursuits/landlegacy/land-protection-guide.md` (not yet committed there, 2026-12-04), beside the NCRP TA application draft (`ncrp_ta_application_landlegacy_draft.md`); it is the reference for each option. It covers 14 options on a spectrum from unrestricted sale to fee transfer to an agency, numbered as in the guide:

| # | Option | Clusters with neighbors? |
|---|---|---|
| 1 | Unrestricted sale | No |
| 2 | Deed restrictions, covenants, right of first refusal | Weakly (reciprocal covenants among neighbors) |
| 3 | Management plans and zoning (NTMP, TPZ, Williamson Act) | Yes. One NTMP can cover several nonindustrial owners (since 2019) |
| 4 | Family LLC, TIC, trust | Weakly (shared road or water entities) |
| 5 | Term contracts (carbon, Safe Harbor, NRCS) | Yes. Carbon aggregation; landscape-scale Safe Harbor |
| 6 | Testamentary easement | No |
| 7 | Working-forest conservation easement | Yes. Multi-tract Forest Legacy and WCB projects |
| 8 | Forever-wild or riparian easement | Yes. Strongest for creek corridors |
| 9 | Conservation buyer, buy-protect-sell | Yes, when a land trust buys contiguous parcels |
| 10 | Charitable remainder trust, remainder gift | No |
| 11 | Transfer to a tribe | Yes. Landscape-scale land return |
| 12 | Community forest | Yes |
| 13 | Fee transfer to a land trust | Partly (contiguity raises priority) |
| 14 | Fee transfer to an agency | Yes. Agencies prefer contiguous, inholding or adjacent land |

The guide sorts owners into three scenarios: **No Transfer** (acting now with no transfer planned), **Succession** (keeping the land in the family for generations) and **Transfer** (selling or giving it away). It argues that neighbors get better results together, for several reasons:

- **Funding priority.** The federal Forest Legacy Program scores projects on Importance, Threat and Strategic fit (up to 30 points each historically), and accepts multi-landowner projects as multiple tracts in one proposal. Strategic fit rewards links to existing protected land and to larger plans.
- **Land trust capacity.** Small isolated parcels are hard for land trusts to take on alone because of their permanent monitoring costs. Packaged with neighbors, they become viable; a Vermont project packaged about 30 landowners, and a foundation covered stewardship costs.
- **Shared transaction costs.** One appraiser, forester, baseline team and grant application can serve many parcels.
- **Program access.** Family-forest carbon programs start at about 30 acres, and compliance carbon needs thousands. Multi-owner NTMPs share one forester.
- **Ecological scale.** Salmon, water and fire operate at watershed scale.
- **Existing cooperation.** The Humboldt County Prescribed Burn Association and Sanctuary Forest's water storage and forbearance program (30+ Mattole households) show neighbors already cooperating.

This layer puts that argument into practice. It finds where aggregation is most valuable and who to approach first.

### 2.2 Who uses it

- **Organization leadership and planners** (a land trust, fire safe council, RCD or watershed group): run the analysis region-wide, get ranked clusters and keystone outreach lists, track conversations.
- **Individual landowners:** see which clusters their parcel falls in and why, so they can approach neighbors with something concrete.
- **Community meetings:** explore anonymized what-if scenarios together ("if the middle parcel joins, this whole corridor qualifies").

## 3. Stewardship Atlas context

> This section reflects a high-level understanding of the Atlas from conversation, not from reading the repo. Verify names and mechanics against the codebase before implementing.

- **Pipeline stages:** inlets (ingest source data), eddies (transform and derive), outlets (publish views such as web maps).
- **Dataswale:** a versioned GeoJSON datastore. Changes are stored as deltas, which give an audit trail.
- **Layers carry an access level:** `public`, `internal` or `admin`. Restricted content is served behind a signed-cookie setup on its own distribution. Some existing web maps are already restricted, for example ones showing gate codes for fire chiefs.
- **Editable fields:** an editable-field schema has been under design. It is the natural home for owner willingness and survey data.

### 3.1 Mapping this layer onto the Atlas

| Atlas piece | This layer |
|---|---|
| Inlets | Parcels, hydrography, basins, roads, protected areas, facilities, vegetation and other attribute sources (Section 9) |
| Eddy: `graph_build` | Geometry in, typed nodes and edges out. Runs when source layers change. |
| Editable layers | Willingness, survey results, local knowledge: sourced, dated node properties |
| Eddy: `lens_run` (parameterized per lens) | Graph + node properties + lens definition in, clusters + scores + reasons + keystones out |
| Dataswale | Stores the graph, clusters per lens and scenarios. Deltas record how clusters change over time. |
| Outlets | Public cluster map, internal planner view, admin outreach view (Section 8) |

## 4. Data model

### 4.1 Principle: node or edge?

- A fact about **one parcel** is a node attribute: acreage, forest cover, livestock use, TPZ status.
- A fact about **a pair** is an edge: two parcels share a boundary.
- **Shared features become nodes too.** Creek reaches, basins, road segments, exits, protected areas and facilities are feature nodes. A parcel "borders BLM" via an edge to the BLM node, and two parcels on the same reach are linked through the reach node.

This heterogeneous graph has two benefits. "Who shares this reach?" becomes a neighbor lookup. And features such as a failing road segment can themselves be scored as keystones.

### 4.2 Node types

| Node type | Examples | Key attributes |
|---|---|---|
| `parcel` | Each assessor parcel (APN) | See 4.3 |
| `reach` | Creek segment between confluences or breaks | Stream order, perennial/intermittent, fish presence (coho, steelhead), critical habitat, length, impairment status |
| `basin` | HUC12 or local subwatershed; also creekless bowls | Area, name, has perennial stream |
| `road_segment` | Road between intersections | Ownership (county, private, USFS/BLM), surface, condition, width, gated, maintenance entity |
| `exit` | Points where the road network leaves the region | Direction, route destination |
| `protected_area` | BLM unit, park, existing easement, land trust or tribal holding | Managing entity, protection type (fee, easement), permanence |
| `facility` | School, fire station, water tank, community center | Role (shelter, staging), capacity |
| `community_group` (optional) | Road association, burn association, water program | Membership, activity |

### 4.3 Parcel attributes

Every attribute value is stored as a record, not a bare value:

```json
{
  "value": "interested",
  "source": "conversation",
  "recorded_by": "planner:alex",
  "date": "2027-03-14",
  "confidence": "high",
  "access": "admin",
  "note": "Wants homesite reserved"
}
```

Missing is different from false. Every lens must handle `unknown` explicitly (Section 6.6).

**Static or derived attributes**, refreshed by `graph_build`:

- Identity: APN, county, acreage, legal parcel count (for homestead carve-outs)
- Land cover: forest cover %, stand age or structure class, old-growth presence, oak woodland, grassland
- Zoning and tax: TPZ, Williamson Act, existing NTMP or THP (from CalTREES), building count
- Hydrology: creek frontage total, springs, steep and unstable slopes
- Fire: fire hazard severity zone, fuel model, recent burn history
- Access: road condition on the parcel's route to the nearest exit (derived from the road graph)
- Ownership class: individual, family entity, timber company, land trust, public, tribal. Store this as a class, not names.
- Existing protection: easement present, holder

**Editable or optional attributes**, often unknown at first:

- **Willingness**, per option family: `unknown`, `not_contacted`, `contacted`, `interested`, `committed`, `declined`. Admin only.
- Owner goals: scenario (No Transfer, Succession or Transfer), timeline, reserved uses wanted.
- Field data: soils, species surveys, cultural sites (handle with tribal consultation and restricted access), road condition verified on the ground.
- Livestock or grazing use; existing management plan quality.

### 4.4 Edge types

Edges store raw facts. Lenses decide what they are worth.

| Edge | Between | Attributes |
|---|---|---|
| `shares_boundary` | parcel–parcel | Shared boundary length |
| `near` (optional) | parcel–parcel | Distance, for parcels across a road or creek that don't touch |
| `fronts` | parcel–reach | Frontage length, bank (one side or both) |
| `in_basin` | parcel–basin | Area fraction |
| `adjoins` | parcel–protected_area | Shared boundary length |
| `accesses_via` | parcel–road_segment | Driveway connection point |
| `near_facility` | parcel–facility | Distance or travel time |
| `flows_into` | reach–reach | Directed downstream link |
| `connects` | road_segment–road_segment | Intersection |
| `leads_to` | road_segment–exit | Terminal segment |
| `member_of` | parcel–community_group | Role |

**Projected parcel–parcel edges** are derived per lens by passing through feature nodes. Examples: co-frontage on the same or adjacent reaches; dependence on the same egress route; membership in the same basin. Compute them on demand, or cache them for common lenses.

### 4.5 Storage sketch

- **Nodes:** GeoJSON features with geometry (parcel polygons, reach lines, segment lines, point facilities) and a `node_type` property.
- **Edges:** GeoJSON features whose geometry is the shared element where one exists (shared boundary line, frontage line). Otherwise geometry is null. Properties hold `source`, `target` and `edge_type`.
- **Editable attributes:** a separate layer keyed by APN, so the graph can be rebuilt without touching editable data. It also keeps admin-level data out of lower-access layers.
- **Lens outputs:** one cluster layer per lens run, keyed by `lens_id` and run date.

## 5. Lenses

### 5.1 What a lens is

A lens is a declarative specification. It should be data (YAML or JSON) where possible, so new lenses don't need new code.

```yaml
id: forever_wild_creek
title: Forever-wild or riparian easement, creek corridor
guide_option: 8
scenarios: [no_transfer, succession, transfer]

eligibility:              # which parcels can join at all
  include:                # every check must pass
    - forest_cover_pct >= 50
    - existing_easement != true
  exclude:                # any match removes the parcel
    - ownership_class in [public]
    - willingness == declined   # internal and admin runs only; see 8.3

node_score:               # 0..1, how well one parcel fits
  terms:
    - {attr: creek_frontage_m, weight: 0.35, transform: log_scaled}
    - {attr: fish_presence, weight: 0.25}
    - {attr: stand_structure_late_seral, weight: 0.20}
    - {attr: threat_score, weight: 0.20}
  unknown_policy: neutral   # neutral | optimistic | pessimistic | interval

connectivity:             # which links make parcels belong together
  mode: corridor          # components | grow | corridor | egress | community
  via: [fronts, flows_into, shares_boundary]
  corridor_feature: reach
  max_gap_m: 300          # allowed gap of non-participating frontage

cluster_constraints:
  min_parcels: 3
  min_acres: 150
  min_frontage_m: 1500

cluster_score:            # modeled on the funder's rubric
  importance: [mean_node_score, fish_presence_any]
  threat: [mean_threat_score, recent_thp_nearby]
  strategic: [adjoins_protected_any, corridor_continuity]
  readiness: [willing_fraction]          # internal and admin only
  weights: {importance: 0.3, threat: 0.3, strategic: 0.3, readiness: 0.1}

explain:
  templates:
    - "{n} parcels share {frontage_mi} miles of {reach_name} frontage"
    - "borders {protected_names}"
```

### 5.2 Starting lens catalog

| Lens | Guide option | Connectivity mode | Key signals |
|---|---|---|---|
| Working-forest easement (Forest Legacy style) | 7 | components or grow | Forest cover, threat, adjacency to protected land, total acres |
| Forever-wild or riparian corridor | 8 | corridor (reaches) | Frontage, fish presence, late-seral stands, continuity |
| Shared NTMP | 3 | components | Timberland, nonindustrial owners, under 2,500 acres combined |
| Carbon aggregation | 5 | components or community | Forest stocking, acres, no existing carbon project |
| Safe Harbor or habitat program | 5 | corridor or basin | Listed species habitat |
| Conservation buyer or acquisition | 9, 13, 14 | grow from protected areas | Inholdings, adjacency to public land, Transfer-scenario owners |
| Tribal land return | 11 | grow | Cultural significance (restricted), adjacency to tribal holdings. Partner-led: see 10.4 |
| Community forest | 12 | components | Forest acres near town or school, public access potential |
| Fire and egress | (non-guide) | egress | Shared exit dependence, road condition, hazard zone |
| Road maintenance association | (non-guide) | egress, private segments only | Parcels relying on the same unmaintained private segments |
| Prescribed burn or grazing | (non-guide) | components | Grassland or oak, livestock parcels, burn history |
| Water storage and forbearance | (non-guide) | corridor | Domestic diversions on low-flow reaches |

## 6. Algorithms

All lenses share one pipeline:

```
lens_run(graph, editable_attrs, lens, scenario_overrides=None):
    attrs   = merge(graph.node_attrs, editable_attrs, scenario_overrides)
    nodes   = [p for p in parcels if eligible(p, lens, attrs)]
    scores  = {p: node_score(p, lens, attrs) for p in nodes}
    G_lens  = project(graph, nodes, lens.connectivity.via, edge_weight_fn(lens))
    clusters = find_clusters(G_lens, lens.connectivity.mode, scores, lens)
    clusters = [c for c in clusters if meets_constraints(c, lens)]
    for c in clusters:
        c.score     = cluster_score(c, lens, attrs)
        c.reasons   = explain(c, lens, graph)
        c.keystones = keystones(c, G_lens, lens)
        c.unknowns  = unknown_report(c, lens, attrs)
    return rank(clusters)
```

The connectivity modes below are the interesting part. Start with Mode A, and add the others as lenses need them.

### 6.1 Mode A: threshold and connected components (baseline)

Keep eligible parcels with a node score above a threshold. Keep only the edge types the lens cares about. Each connected component is a candidate cluster.

- **Pros:** simple, fast, fully explainable, deterministic.
- **Cons:** one long thin chain can join unrelated areas; the threshold is a blunt instrument.
- **Mitigation:** split large components with Mode D, or require edges above a minimum weight (a 3-meter shared corner shouldn't count).

### 6.2 Mode B: seeded growth

Start from **seeds**: committed or interested owners, high-scoring parcels, or feature nodes such as a BLM boundary or a failing road segment. Grow greedily. At each step, add the neighbor that most improves the cluster score. Stop when no neighbor improves it, or when a constraint (max size, max acres) is reached.

- This matches how outreach actually works: start from willing people and expand outward.
- Run from every seed, then merge clusters that overlap heavily (for example, Jaccard similarity above 0.6).
- Willingness can be a seed in internal runs. Public runs seed only from GIS facts (Section 8.3).

### 6.3 Mode C: corridor (linear features)

For creek and other linear lenses, contiguity along the feature matters more than parcel adjacency.

1. Walk the reach network (`flows_into` edges) in order.
2. For each reach, compute the share of its frontage owned by eligible parcels, weighted by node score.
3. A cluster is a maximal run of connected reaches where eligible frontage coverage stays above a threshold, allowing gaps up to `max_gap_m`.
4. Report **continuity**: the fraction of the corridor covered, and where the gaps are.

The gaps are directly actionable. Usually a gap is one or two parcels whose owners are the keystones for the whole corridor.

### 6.4 Mode D: community detection (dense regions)

Project the graph to weighted parcel–parcel edges for the lens. Then run a community detection algorithm such as Leiden (via `leidenalg` on igraph), or Louvain in NetworkX.

- Useful when components are large and a lens has no natural linear or tree structure, such as carbon aggregation over a forested region.
- Leiden returns a partition. Keep only communities that meet the lens constraints and score threshold, and drop the rest, so the output stays non-exhaustive.
- Use the resolution parameter to control cluster size. Expose it as a lens setting.
- Treat it as a secondary method. Its clusters are harder to explain than components or corridors.

### 6.5 Mode E: egress and dependence (dominators)

For fire, egress and road lenses, the question is "who depends on the same road to get out?"

1. Build the road graph from segments and intersections. Attach parcels through `accesses_via`. Add a super-sink connected to every exit.
2. Compute the **dominator tree** with respect to the super-sink, on the reversed graph (NetworkX `immediate_dominators`). A segment dominates a parcel if every route from that parcel to any exit passes through it.
3. Each dominating segment defines a natural cluster: all parcels it dominates. A segment that is the only way out for 40 households is a single point of failure.
4. Score a cluster by the number of dependent parcels or people, the hazard zone, and the condition and ownership of the dominating segment. A private, failing segment dominating many parcels ranks highest.
5. Add exit-dependence groupings: parcels whose shortest route uses exit 1 versus exit 2. Also flag parcels with only one exit.

Here the keystones are road segments rather than people. The outreach list becomes "the owners along segment X, plus whoever is responsible for it."

### 6.6 Unknowns

Every attribute can be `unknown`. Each lens chooses a policy:

- **`neutral`:** substitute the regional median.
- **`optimistic` / `pessimistic`:** substitute a best or worst plausible value.
- **`interval` (recommended):** score each cluster twice, once optimistic and once pessimistic. Report the range, for example "score 0.55–0.82".

From the interval runs, compute **value of information**: for each unknown, how much would resolving it change the cluster's rank? The output is a fieldwork list, for example "survey soils on parcels 12 and 14; it decides whether this cluster qualifies." Clusters with wide intervals get flagged "promising, needs survey."

### 6.7 Keystones

A keystone is a parcel, or a feature node, whose participation decides whether a cluster works. Three ways to find them:

1. **Structural:** articulation points (cut vertices) and bridges in the cluster's lens subgraph. For corridors, these are parcels whose frontage fills a gap. For egress, they are dominating segments.
2. **Leave-one-out:** for each member, rerun the lens with that parcel removed. Record the score drop, whether the cluster still meets its constraints, and whether it splits. Rank members by impact.
3. **Join-one-in:** for each non-member next to the cluster, rerun with that parcel added, or with its willingness set to `committed`. This finds **catalyst parcels**: ones that would make a marginal cluster viable, or connect two clusters.

Each keystone record carries its reason, for example: "Owner of the parcel bridging the two North Fork reaches. If they join, a 9-parcel, 1,400-acre easement cluster becomes viable; if they decline, it splits into two clusters too small for Forest Legacy."

Keystone lists are the most sensitive output of the system and are admin only (Section 8).

### 6.8 Willingness

- `committed` and `interested` owners boost readiness, and can seed Mode B.
- `declined` removes the parcel from internal and admin runs. In corridor and egress lenses, a declined parcel can also block continuity, which is often decisive.
- `unknown` and `not_contacted` are neutral. Their keystone impact is what prioritizes outreach.
- Willingness is tracked per option family. An owner might say no to an easement and yes to a road association.

### 6.9 Scoring and explanation

- **Node scores** are lens-specific weighted sums of normalized attributes, between 0 and 1.
- **Cluster scores** follow the funder's rubric where one exists. Forest Legacy, for example, scores Importance, Threatened and Strategic. Keep the components visible so planners can see why a cluster ranks where it does.
- **Explanations** are generated from the facts behind the cluster: shared features, totals, adjacencies, continuity, and the drivers of each score component. They are short and concrete, written for a landowner to read. They are a first-class output, not decoration.

### 6.10 Performance

A county has tens of thousands of parcels, and a community area a few hundred to a few thousand. Graph build is dominated by spatial joins; use spatial indexes (GeoPandas `sjoin`). Lens runs on a few thousand nodes take milliseconds to seconds. Leave-one-out keystone analysis is cluster size times one lens run, which is fine for clusters of up to about 100 parcels. That makes interactive what-if feasible without precomputation, but caching per-lens projections helps.

## 7. Worked example: the three-forks community

A thought experiment for testing the design. It can also become a synthetic test fixture (Section 11).

### 7.1 The world

- About 60 parcels: a few 300-acre timber holdings, many 20–40-acre homesteads.
- **North fork:** perennial creek with salmonid habitat. The region's northern edge borders a large protected BLM forest.
- **South fork:** perennial creek. Its southern edge borders other communities, not protected land.
- **Central basin:** a bowl with no full-time creek. It is a clear geographic unit, but has no stream to cluster around.
- **Roads:** two exits on opposite sides of the region. Some segments are county-maintained and in decent shape. Some subnetworks are entirely private and unmaintained, and a smaller subset of those are in bad repair.
- **Facilities:** a community school, roughly central.
- **Land use:** one or two parcels raise livestock.

### 7.2 Graph highlights

- Feature nodes: reaches on both forks, three basin nodes, about 30 road segments, 2 exits, 1 BLM protected area, the school.
- North fork parcels have `fronts` edges to reaches and, along the north edge, `adjoins` edges to BLM.
- Central basin parcels connect only through `shares_boundary`, `in_basin` and roads. They have no `fronts` edges.
- Parcels behind bad private segments have those segments as dominators.

### 7.3 Lens results (expected)

| Lens | What lights up | Why |
|---|---|---|
| Forever-wild or riparian corridor | North fork, strong; south fork, weaker | North fork has fish habitat, continuity and BLM adjacency (high Strategic). South fork has a creek but no protected neighbor. |
| Working-forest easement | North fork timber holdings plus adjacent homesteads | Large forested acreage touching BLM. A strong multi-tract Forest Legacy candidate. |
| Fire and egress | Groups behind each bad private segment; split by exit dependence | Ignores creeks entirely. Failing segments are keystones; the school is a shelter and priority anchor. |
| Road maintenance association | Owners along the unmaintained private subnetworks | Directly actionable as a road association, or as a grant application for repairs. |
| Grazing or prescribed burn | Livestock parcels and nearby grassland or oak, likely in the central basin | Fuel reduction by grazing ties back to fire. |
| Basin-scale planning | Central basin as a unit | The bowl clusters only under basin and fire lenses. This is why one graph with many lenses beats a single partition. |

### 7.4 Expected keystones

- The north fork parcel whose frontage bridges two otherwise-separated stretches of the corridor.
- A timber holding whose acreage pushes a north fork cluster over a funder's size threshold.
- The worst private road segment, which every parcel behind it depends on, and the owners along it.
- A livestock parcel that seeds the grazing cluster.

### 7.5 Scenario walk-through

Starting state: no willingness data. The north fork corridor scores 0.55–0.82 (interval), with a 400 m gap at one parcel.

1. A planner marks three north fork owners `interested`. Readiness rises.
2. The gap parcel's owner is the top keystone. A what-if run with that parcel set to `committed` shows full continuity, and the cluster clears the Forest Legacy size threshold.
3. The planner prioritizes that conversation. The public outlet meanwhile shows "North fork corridor: 2.1 miles of salmon habitat bordering BLM. One gap; if it closes, the corridor is continuous," with no names.

## 8. Interface and access levels

### 8.1 Outlets

| Outlet | Access | Shows |
|---|---|---|
| Public cluster map | `public` | Cluster outlines per lens, reasons, score bands (High, Medium, Emerging), anonymous what-if ("if the middle parcel joins"). Built from GIS facts only. |
| Planner view | `internal` | Exact scores and intervals, keystones (without owner names), fieldwork list, scenario runs, cluster history |
| Outreach view | `admin` | Owner names and contacts, willingness with notes, keystone outreach list with reasons, conversation log |

### 8.2 Interface elements

- **Lens picker:** one lens at a time, or an overlay showing the parcels that fall in several lenses.
- **Cluster card:** members, totals, score components, reasons, unknowns, keystones (internal and admin).
- **Parcel card:** every cluster the parcel belongs to across lenses, with reasons. A good landowner-facing view.
- **What-if panel:** toggle willingness or an attribute on selected parcels and rerun; show the clusters that appear, grow, shrink or dissolve.
- **History:** how a cluster's score and membership changed over time, from dataswale deltas.

### 8.3 Privacy and community rules

- **Willingness is admin only.** Never show identified willingness publicly, even indirectly.
- **Public clusters are computed without willingness.** If declined parcels were removed before computing public outlines, the gaps would reveal who said no. Public runs use only GIS-derived facts.
- **No individual blame in group settings.** In meetings, show scenarios by position ("the middle parcel"), never by name. Avoid displays like "this one owner's no kills the cluster."
- **Minimum public cluster size,** for example 3 parcels, so a cluster outline doesn't single out one or two households.
- **Ownership class, not owner names,** in the graph. Names live in admin-level editable data only.
- **Cultural site data** is held at the highest restriction level and used only with tribal consent. A tribal land-return lens should be designed with, and led by, tribal partners.
- **Keystone lists are the most sensitive output.** "These five people decide everything" is admin only, and the reasons attached to each name are worded respectfully.

## 9. Candidate data sources

Verify availability, licensing and currency for each.

| Need | Candidate sources |
|---|---|
| Parcels | Humboldt and Mendocino county assessor or GIS parcel layers |
| Creeks and reaches | USGS NHDPlus High Resolution; CDFW stream layers |
| Basins | USGS Watershed Boundary Dataset (HUC12); local subwatershed definitions |
| Fish habitat | CDFW BIOS; NOAA Fisheries critical habitat for coho and steelhead |
| Protected areas | California Protected Areas Database (CPAD); California Conservation Easement Database (CCED); BLM surface management |
| Roads | County road layers; TIGER/Line; OpenStreetMap; local knowledge for private roads and condition |
| Vegetation and stand structure | CAL FIRE FRAP vegetation; LEMMA GNN structure maps; LiDAR where available |
| Fire hazard | CAL FIRE Fire Hazard Severity Zones; fire perimeters |
| Timber harvest | CAL FIRE CalTREES (THPs, NTMPs) |
| Zoning | County zoning (TPZ); Williamson Act enrollment |
| Soils | NRCS SSURGO |
| Facilities | County data; local knowledge |

## 10. Build plan

### Phase 0: Data inventory

Pick a pilot area (a real watershed, or the synthetic three-forks world first). Confirm the inlets in Section 9 and the Atlas layer conventions.

### Phase 1: Graph build eddy

Parcels, reaches, basins, protected areas and boundaries in; `shares_boundary`, `fronts`, `in_basin` and `adjoins` edges out. Write tests against the synthetic fixture.

### Phase 2: First lenses

- Lens specification format (YAML) and a `lens_run` eddy.
- Mode A (components) and Mode C (corridor).
- Two lenses: working-forest easement and riparian corridor.
- Reason generation.
- A public outlet that shows clusters and reasons.

### Phase 3: Roads and egress

Road segments, exits and facilities. Mode E (dominators). Fire and egress, and road association, lenses.

### Phase 4: Editable attributes and keystones

- Editable layer with sourced, dated values.
- Willingness states.
- Unknown handling and score intervals.
- Leave-one-out and join-one-in keystones.
- Internal and admin outlets.

### Phase 5: What-if interface

Scenario overrides, interactive reruns, cluster history.

### Phase 6: More lenses and methods

Mode B (seeded growth), Mode D (community detection), carbon, shared NTMP, community forest, acquisition and burn lenses. Tribal lens only with partners.

### 10.1 Prototype (scvfd, December 2026)

*Moved 2026-12-22: the layers and `land_webmap` now live in their own atlas, `land_clusters`. The pilot area is unchanged.*

A sprint to something visible, not the general system above. Branch `feature/land-clusters`; code and run steps in `scripts/land_clusters/` (README there). The aim is a map Scot and Tim can look at, so choices favor speed and simplicity over accuracy and reuse.

**What it is not.** No lens YAML, no graph stored in the dataswale, no editable willingness layer, no public or internal outlets, no what-if UI. The lenses are Python functions with their thresholds in plain dicts. The analysis is a one-off script in the style of `scripts/easement_986_236/`. Generalize only after it has shown something worth keeping.

**Pilot area:** scvfd (Salmon Creek). It already has NHD `creeks`, `buildings`, `thp_boundaries` and `roads`, and the North Fork THP below Gilham Butte is the TA application's motivating story.

**Inputs:**

| Input | Source | Notes |
|---|---|---|
| Parcels | `shared/humboldt_parcels.geojson`, 611 assessor parcels meeting the bbox (edge parcels kept whole) | The existing `parcels` layer is left alone: it is mixed with Overture addresses and serves as scvfd's address source (#265). |
| `canopy_cover` (layer) | NLCD/USFS Tree Canopy Cover 2021, 30 m, clipped by the MRLC WCS | `s3_geotiff` → raster delta applied by hand (#187) → `tiff_to_cog`, `cog: true`. |
| `protected_areas` (layer) | CPAD holdings + CCED easements (CNRA ArcGIS REST, bbox + ~2 km) | 166 polygons: Humboldt Redwoods SP, BLM, many Save the Redwoods League easements. A parcel more than half covered counts as already protected. |
| Creeks | Existing NHD `creeks` | Perennial (FCode 46006, 55800) stands in for fish habitat. |
| Roads | Existing `roads` (Humboldt County) | Endpoints snapped at 5 m. Any road reaching the atlas edge is an exit, as in the Evacuation Game. County roads = Local, Collector, Arterial; the rest (Private, Unclassified, blank) are not county-maintained. |
| Interest | `scripts/land_clusters/interest_FAKE.csv`, keyed by `pid` | **Fabricated.** Written after a first GIS-only run, to make the demo interesting: a declined owner on a corridor bridge, a declined owner on a critical forest parcel, interested owners, owners whose interest changes nothing. Filename, every row and the map layer say it's fake. |

**Parcel attributes:** `acres`, `canopy_pct` (zonal mean), `creek_frontage_m` (perennial), `building_count`, `adjoins_protected_m`, `thp_dist_m`, `protected`, `road` (access segment: the road nearest the largest building, else the parcel centre, within 400 m), `interest`.

**Edges:** `shares_boundary` (shared length ≥ 20 m), parcel→reach `fronts`, reach→reach links, and the road graph (segments between junctions).

**Eligibility** is two lists per lens: `include` checks that must all pass (`canopy_pct >= 50`) and `exclude` names any of which removes the parcel (`protected`, `declined`, `no_road`). The popup's `excluded_by` names the first check a parcel failed.

**Four lenses**, chosen so their clusters differ:

| Lens (layer) | Eligible | Clusters | Keystones |
|---|---|---|---|
| Working-forest easement, option 7 (`land_forest`) | canopy ≥ 50%, ≥ 10 acres | Components of `shares_boundary` (Mode A), ≥ 3 parcels and 150 acres. Components over 30 parcels split by Louvain (Mode D), since the forest is nearly continuous. | `critical` (cluster fails without it), `bridge` (cut vertex whose loss leaves the largest piece under 75% of the acres), `gap` (non-member touching two clusters) |
| Riparian corridor, option 8 (`land_riparian`) | canopy ≥ 40%, ≥ 2 acres | Runs of reaches at least half held by eligible or protected land, bridged across gaps ≤ 400 m (Mode C); ≥ 3 parcels, ≥ 1.5 km | Leave-one-out: `critical`, `bridge` (longest piece under 75%); `gap` parcels on bridged reaches |
| Prescribed burn / grazing (`land_burn`) | canopy ≤ 35%, ≥ 5 acres | As forest, ≥ 3 parcels and 40 acres; roughly the inverse of option 7 | As forest |
| Shared egress / road association (`land_egress`) | has an access road (declined owners still count: interest doesn't move roads) | Dominator tree of the road graph rooted at a super-exit (Mode E). A parcel's cluster is the non-county segment nearest the exit that every route out of its road passes through: the entrance to a private road system. Its own segment counts only if it dead-ends. ≥ 3 parcels. | The entrance segment (`bottleneck`), drawn as a road |

Scores are Importance, Threat, Strategic and Readiness, each 0..1, weighted per lens (forest and riparian 0.3/0.3/0.3/0.1; burn 0.35/0.35/0.2/0.1; egress 0.45/0.45/0/0.1). Threat is THP proximity for forest and riparian, buildings on the open land for burn, and road length behind the entrance plus canopy for egress. Each cluster and keystone has a one-line reason.

**View: `land_webmap`**, an admin webmap in `land_clusters` at `land_clusters/staging/outlets/land_webmap/`. Each lens is its own pair of layers, toggled in the Visibility panel so lenses can be compared:
- **`{lens}`:** every parcel. Fill color = cluster (categorical); fill opacity = the cluster's score band, by rank within the lens (top third High 0.8, Medium 0.5, Low 0.22). Eligible non-members are faint gray, ineligible parcels transparent, already-protected parcels green. The popup shows cluster, band, scores, keystone, reason, interest and `excluded_by`.
- **`{lens}_keystones`:** keystone outlines (parcel boundaries or road segments). Black for critical and bridge, magenta for gap, red for road bottlenecks. The popup gives the reason.
- **`land_parcels`:** all shared attributes, outline only.

Forest starts on; the other lenses start hidden. The layers load from `land_clusters/imports/` with `s3_geojson` and `bbox_filter: false`, so edge parcels stay. On the cloud, "admin" means anyone with a login to that atlas; acceptable for GIS facts and fake interest, not for real willingness data (#228).

**Tests** (`python/tests/test_land_clusters.py`, networkx only), on small hand-built graphs:
- clusters contain only eligible parcels and meet their constraints
- `excluded_by` names the failing check
- forest and riparian keystones: bridge, critical, gap; a non-keystone stays out
- a declined parcel dissolves a forest cluster and breaks a corridor
- egress: dominator chains, the cluster behind a private entrance, and a second way out dissolving it
- burn takes open land only
- the numbers in each reason match the totals

### 10.2 Suggested stack

Python with GeoPandas and Shapely for geometry; NetworkX for graphs (dominators, articulation points, components); optionally igraph and `leidenalg` for community detection; PyYAML for lens specs. Fit to Atlas conventions where they differ.

## 11. Testing

- **Synthetic fixture:** generate the three-forks world (Section 7) as GeoJSON with known answers: expected clusters per lens, expected keystones, expected dominators.
- **Property tests:**
  - Clusters never include ineligible parcels.
  - Public runs are unchanged by willingness edits.
  - Removing a non-keystone doesn't break its cluster.
  - Every cluster meets its lens constraints.
- **Explanation tests:** every cluster has at least one reason, and every number in a reason matches the computed totals.
- **Regression:** snapshot cluster outputs per lens to catch unintended changes when lenses or data change.

## 12. Open questions

1. **Lens weights.** Who sets them, and how? Start with funder rubrics where they exist. Should planners be able to tune weights in the interface?
2. **Cluster size limits.** Funders and land trusts have practical maximums, such as number of landowners per application. Collect these per program.
3. **Overlapping clusters within one lens.** Mode B can produce overlaps. Merge them, keep the best, or show alternatives?
4. **Edge weight thresholds.** What counts as meaningful adjacency: minimum shared boundary length, and treatment of parcels across a road?
5. **Temporal decay.** Should willingness confidence fade with time since the last conversation?
6. **Cross-lens synergy.** Should the system surface parcels that sit in strong clusters for several lenses, such as one outreach conversation covering both easement and road association?
7. **Ownership aggregation.** One owner often holds several APNs. Group parcels by owner (admin-level data) so a single owner isn't counted as several neighbors.
8. **Owner-facing view.** Should landowners sign in to see their own parcel's clusters and record their own interest? That has privacy and verification implications.
9. **Tribal partnership.** How should tribal partners shape the land-return lens and cultural data handling?
10. **Region boundaries.** Clusters near the study-area edge may extend outside it. Pad the graph build with a buffer.
11. **Outcome tracking.** When a cluster turns into a real project, record the outcome to calibrate lens weights over time.

## 13. Glossary

- **Lens:** a specification for one purpose (an easement type, a grant, a program) that selects, scores and connects parcels on the shared graph.
- **Cluster:** a group of parcels that a lens finds would work well together. Clusters can overlap across lenses and need not cover every parcel.
- **Keystone:** a parcel or feature whose participation decides whether a cluster works.
- **Catalyst parcel:** a non-member whose joining would make a marginal cluster viable.
- **Corridor:** a cluster defined by continuity along a linear feature such as a creek.
- **Dominator:** a road segment that every route from a set of parcels to any exit must pass through.
- **Value of information:** how much resolving an unknown attribute would change a cluster's rank.
- **Scenarios (from the guide):** No Transfer (acting now), Succession (keeping the land in the family), Transfer (selling or giving it away).
- **Atlas terms:** inlet (ingest), eddy (transform), outlet (publish), dataswale (versioned GeoJSON store), access levels (public, internal, admin).
