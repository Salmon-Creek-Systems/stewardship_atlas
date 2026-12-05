"""Land-protection clusters prototype, step 2: lenses over the parcel graph.

One-off prototype (documents/development/atlas-clustering-design.md §10.1).
Pure Python + networkx, so it can be tested without geopandas.

`graph` is the dict build_graph.py writes:
    parcels        {pid: {acres, canopy_pct, building_count, creek_frontage_m,
                          thp_dist_m, adjoins_protected_m, adjoins_protected,
                          protected, road}}
    parcel_edges   [[pid, pid, shared_m], ...]
    fronts         [[pid, reach_id, length_m], ...]
    reaches        {reach_id: {length_m, name}}
    reach_edges    [[reach_id, reach_id], ...]
    roads          {segment_id: {length_m, name, functional, county, ends: [node, node]}}
    exits          [node, ...]   road nodes at the atlas edge
`interest` is {pid: level}, level one of INTEREST_VALUE's keys.

Each lens returns
    {'clusters': [...],                      best first, ids 1..n
     'parcels': {pid: {score, eligible, excluded_by, cluster, keystone}},
     'keystones': {id: {kind, type, cluster, reason}}}
where a keystone id is a pid (kind 'parcel') or a road segment id (kind 'road').
"""
import math

import networkx as nx

INTEREST_VALUE = {'committed': 1.0, 'interested': 0.7, 'contacted': 0.3,
                  'not_contacted': 0.0, 'unknown': 0.0, 'declined': 0.0}

DEFAULT_WEIGHTS = {'importance': 0.3, 'threat': 0.3, 'strategic': 0.3, 'readiness': 0.1}

# Eligibility is two lists. `include`: every check must pass. `exclude`: any
# that matches removes the parcel. A check is (attribute, op, value), or a
# name from EXCLUDES.
EXCLUDES = {
    'protected': lambda pid, p, interest: bool(p['protected']),
    'declined': lambda pid, p, interest: interest.get(pid) == 'declined',
    'no_road': lambda pid, p, interest: not p.get('road'),
}
OPS = {'>=': lambda a, b: a >= b, '<=': lambda a, b: a <= b, '>': lambda a, b: a > b}

# Option 7: working-forest easement (Forest Legacy style)
FOREST = {
    'include': [('canopy_pct', '>=', 50), ('acres', '>=', 10)],
    'exclude': ['protected', 'declined'],
    'min_parcels': 3, 'min_cluster_acres': 150,
    'max_parcels': 30,          # bigger components are split (Louvain)
    'louvain_resolution': 1.0, 'seed': 1,
    'bridge_share': 0.75,       # a split only counts if the largest piece keeps less than this
}

# Option 8: riparian / forever-wild creek corridor
RIPARIAN = {
    'include': [('canopy_pct', '>=', 40), ('acres', '>=', 2)],
    'exclude': ['protected', 'declined'],
    'min_member_frontage_m': 30,  # a member must hold at least this much creek
    'good_coverage': 0.5,         # share of a reach held by eligible or protected land
    'max_gap_m': 400,             # longest run of uncovered reaches bridged
    'min_parcels': 3, 'min_corridor_m': 1500,
    'bridge_share': 0.75,
}

# Prescribed burn / grazing: open land, roughly the inverse of FOREST
BURN = {
    'include': [('canopy_pct', '<=', 35), ('acres', '>=', 5)],
    'exclude': ['protected', 'declined'],
    'min_parcels': 3, 'min_cluster_acres': 40,
    'max_parcels': 30, 'louvain_resolution': 1.0, 'seed': 1,
    'bridge_share': 0.75,
    'weights': {'importance': 0.35, 'threat': 0.35, 'strategic': 0.2, 'readiness': 0.1},
}

# Shared egress / road association: everyone behind one non-county road
EGRESS = {
    'include': [],
    'exclude': ['no_road'],     # willingness doesn't move roads; declined still counts
    'min_parcels': 3,
    'weights': {'importance': 0.45, 'threat': 0.45, 'strategic': 0.0, 'readiness': 0.1},
}


def ramp(x, lo, hi):
    """x mapped linearly onto 0..1 between lo and hi, clamped."""
    if x is None:
        return 0.0
    return max(0.0, min(1.0, (x - lo) / (hi - lo)))


def log_ramp(x, lo, hi):
    return ramp(math.log(max(x, 1e-9)), math.log(lo), math.log(hi))


def miles(m):
    return round(m / 1609.344, 1)


def eligibility(pid, P, interest, params):
    """(eligible, reason it isn't). Reason names the first failing check."""
    p = P[pid]
    for attr, op, value in params['include']:
        if p.get(attr) is None or not OPS[op](p[attr], value):
            return False, f"{attr} {p.get(attr)} not {op} {value}"
    for name in params['exclude']:
        if EXCLUDES[name](pid, p, interest):
            return False, name
    return True, ''


def eligible_set(P, interest, params):
    status = {pid: eligibility(pid, P, interest, params) for pid in P}
    return {pid for pid, (ok, _) in status.items() if ok}, {pid: why for pid, (_, why) in status.items()}


def readiness(members, interest):
    if not members:
        return 0.0
    return sum(INTEREST_VALUE.get(interest.get(p, 'unknown'), 0.0) for p in members) / len(members)


def thp_threat(members, P):
    """Near a filed THP = high threat."""
    nearest = min(P[p]['thp_dist_m'] for p in members)
    return 1.0 - ramp(nearest, 500, 8000), nearest


def strategic(members, P):
    total = sum(P[p]['adjoins_protected_m'] for p in members)
    names = sorted({n for p in members for n in P[p]['adjoins_protected']})
    return ramp(total, 0, 3000), total, names


def combine(parts, weights=None):
    weights = weights or DEFAULT_WEIGHTS
    return round(sum(weights[k] * parts[k] for k in weights), 3)


def _finish(clusters):
    """Sort best first, number 1..n."""
    clusters.sort(key=lambda c: -c['score'])
    for i, c in enumerate(clusters, 1):
        c['id'] = i
    return clusters


def _result(P, eligible, why, clusters, keystones, node_score):
    member_of = {p: c['id'] for c in clusters for p in c['members']}
    parcels = {pid: {'score': node_score(P[pid]) if pid in eligible else 0.0,
                     'eligible': pid in eligible,
                     'excluded_by': why[pid],
                     'cluster': member_of.get(pid),
                     'keystone': keystones[pid]['type'] if pid in keystones else ''}
               for pid in P}
    return {'clusters': clusters, 'parcels': parcels, 'keystones': keystones}


# ---------------------------------------------------------------------------
# Adjacency lenses: forest (option 7) and burn / grazing
# ---------------------------------------------------------------------------

def _adjacency_groups(G, params):
    """Connected components; any over max_parcels split by Louvain."""
    groups = []
    for comp in nx.connected_components(G):
        if len(comp) <= params['max_parcels']:
            groups.append(set(comp))
            continue
        sub = G.subgraph(comp)
        for com in nx.community.louvain_communities(
                sub, weight='shared_m', resolution=params['louvain_resolution'],
                seed=params['seed']):
            groups.append(set(com))
    return groups


def meets(members, P, params):
    return (len(members) >= params['min_parcels']
            and sum(P[p]['acres'] for p in members) >= params['min_cluster_acres'])


def _adjacency_lens(graph, interest, params, cluster_fn, node_score, noun):
    P = graph['parcels']
    eligible, why = eligible_set(P, interest, params)
    G = nx.Graph()
    G.add_nodes_from(eligible)
    G.add_edges_from((a, b, {'shared_m': m}) for a, b, m in graph['parcel_edges']
                     if a in eligible and b in eligible)

    clusters = _finish([cluster_fn(g, P, interest) for g in _adjacency_groups(G, params)
                        if meets(g, P, params)])
    member_of = {p: c['id'] for c in clusters for p in c['members']}

    keystones = {}
    for c in clusters:
        sub = G.subgraph(c['members'])
        cut = set(nx.articulation_points(sub))
        for p in c['members']:
            rest = set(c['members']) - {p}
            if not meets(rest, P, params):
                keystones[p] = {'kind': 'parcel', 'type': 'critical', 'cluster': c['id'],
                                'reason': f"Without it, {noun} cluster #{c['id']} falls below "
                                          f"{params['min_parcels']} parcels or "
                                          f"{params['min_cluster_acres']} acres"}
            elif p in cut:
                # A cut vertex only matters if it splits off a real share of the land.
                pieces = list(nx.connected_components(sub.subgraph(rest)))
                largest = max(sum(P[q]['acres'] for q in piece) for piece in pieces)
                if largest < params['bridge_share'] * c['acres']:
                    keystones[p] = {'kind': 'parcel', 'type': 'bridge', 'cluster': c['id'],
                                    'reason': f"Holds {noun} cluster #{c['id']} together: without it, "
                                              f"it splits in {len(pieces)} and the largest piece "
                                              f"keeps {round(100 * largest / c['acres'])}% of the acres"}

    # Gaps: non-members whose land touches two or more clusters.
    full = nx.Graph()
    full.add_edges_from((a, b) for a, b, _ in graph['parcel_edges'])
    for pid in P:
        if pid in member_of or pid not in full or P[pid]['protected']:
            continue
        touching = sorted({member_of[n] for n in full.neighbors(pid) if n in member_of})
        if len(touching) >= 2:
            keystones[pid] = {'kind': 'parcel', 'type': 'gap', 'cluster': touching[0],
                              'reason': f"Not in a cluster ({why[pid] or 'too small'}), but touches "
                                        f"{noun} clusters {', '.join('#' + str(t) for t in touching)}"}
            for cid in touching:
                clusters[cid - 1].setdefault('gaps', []).append(pid)

    for c in clusters:
        c['keystones'] = {p: k['type'] for p, k in keystones.items()
                          if k['cluster'] == c['id'] and k['type'] != 'gap'}
    return _result(P, eligible, why, clusters, keystones, node_score)


def forest_node_score(p):
    return round(0.4 * ramp(p['canopy_pct'], 50, 85)
                 + 0.4 * log_ramp(max(p['acres'], 1), 10, 500)
                 + 0.2 * (1.0 if p['adjoins_protected_m'] > 0 else 0.0), 3)


def forest_cluster(members, P, interest):
    acres = sum(P[p]['acres'] for p in members)
    frontage = sum(P[p]['creek_frontage_m'] for p in members)
    t, nearest = thp_threat(members, P)
    s, adjoin_m, names = strategic(members, P)
    parts = {
        'importance': round(0.6 * log_ramp(acres, 150, 3000) + 0.4 * ramp(frontage, 0, 5000), 3),
        'threat': round(t, 3),
        'strategic': round(s, 3),
        'readiness': round(readiness(members, interest), 3),
    }
    reason = f"{len(members)} forested parcels, {round(acres):,} acres"
    if frontage >= 100:
        reason += f", {miles(frontage)} mi of perennial creek"
    if names:
        reason += f"; borders {', '.join(names[:3])}"
    if nearest < 50:
        reason += "; includes land next to a filed THP"
    elif nearest < 3000:
        reason += f"; {nearest / 1000:.1f} km from a filed THP"
    return {'members': sorted(members), 'acres': round(acres, 1),
            'frontage_m': round(frontage), 'adjoins_protected_m': adjoin_m,
            'parts': parts, 'score': combine(parts), 'reason': reason}


def working_forest(graph, interest=None, params=FOREST):
    return _adjacency_lens(graph, interest or {}, params, forest_cluster,
                           forest_node_score, 'forest')


def burn_node_score(p):
    return round(0.5 * (1 - ramp(p['canopy_pct'], 0, 35))
                 + 0.5 * log_ramp(max(p['acres'], 1), 5, 200), 3)


def burn_cluster(members, P, interest):
    acres = sum(P[p]['acres'] for p in members)
    buildings = sum(P[p]['building_count'] for p in members)
    canopy = sum(P[p]['canopy_pct'] * P[p]['acres'] for p in members) / acres
    s, _, names = strategic(members, P)
    parts = {
        'importance': round(log_ramp(acres, 40, 1000), 3),
        # Open land with homes on it is where fuel work protects the most.
        'threat': round(ramp(buildings, 0, 15), 3),
        'strategic': round(s, 3),
        'readiness': round(readiness(members, interest), 3),
    }
    reason = (f"{len(members)} open parcels, {round(acres):,} acres at {round(canopy)}% canopy, "
              f"{buildings} building{'s' if buildings != 1 else ''}")
    if names:
        reason += f"; borders {', '.join(names[:2])}"
    return {'members': sorted(members), 'acres': round(acres, 1), 'buildings': buildings,
            'parts': parts, 'score': combine(parts, BURN['weights']), 'reason': reason}


def burn_grazing(graph, interest=None, params=BURN):
    return _adjacency_lens(graph, interest or {}, params, burn_cluster,
                           burn_node_score, 'burn')


# ---------------------------------------------------------------------------
# Riparian corridor (option 8)
# ---------------------------------------------------------------------------

def riparian_node_score(p):
    return round(0.6 * ramp(p['creek_frontage_m'], 0, 1500)
                 + 0.4 * ramp(p['canopy_pct'], 40, 85), 3)


def _corridors(graph, eligible, params):
    """The reach-level algorithm. Returns a list of (good_reaches, gap_reaches)."""
    P, R = graph['parcels'], graph['reaches']
    covered = {r: 0.0 for r in R}
    for pid, r, length in graph['fronts']:
        if r in covered and (pid in eligible or P[pid]['protected']):
            covered[r] += length
    good = {r for r in R if covered[r] / max(R[r]['length_m'], 1e-9) >= params['good_coverage']}

    RG = nx.Graph()
    RG.add_nodes_from(R)
    RG.add_edges_from(tuple(e) for e in graph['reach_edges'])

    # Runs of good reaches, merged across short runs of bad ones.
    good_runs = [set(c) for c in nx.connected_components(RG.subgraph(good))]
    run_of = {r: i for i, run in enumerate(good_runs) for r in run}
    merged = nx.Graph()
    merged.add_nodes_from(range(len(good_runs)))
    gaps_between = {}
    for bad in nx.connected_components(RG.subgraph(set(R) - good)):
        if sum(R[r]['length_m'] for r in bad) > params['max_gap_m']:
            continue
        touching = {run_of[n] for r in bad for n in RG.neighbors(r) if n in run_of}
        if len(touching) < 2:
            continue
        touching = sorted(touching)
        for a in touching[1:]:
            merged.add_edge(touching[0], a)
        gaps_between.setdefault(frozenset(touching), set()).update(bad)

    corridors = []
    for group in nx.connected_components(merged):
        reaches = set().union(*(good_runs[i] for i in group))
        gaps = set()
        for key, bad in gaps_between.items():
            if key <= group:
                gaps |= bad
        corridors.append((reaches, gaps))
    return corridors


def _riparian_clusters(graph, interest, eligible, params):
    P, R = graph['parcels'], graph['reaches']
    by_reach = {}
    for pid, r, length in graph['fronts']:
        by_reach.setdefault(r, []).append((pid, length))

    clusters = []
    for reaches, gaps in _corridors(graph, eligible, params):
        held = {}
        for r in reaches:
            for pid, length in by_reach.get(r, []):
                if pid in eligible:
                    held[pid] = held.get(pid, 0.0) + length
        members = {p for p, m in held.items() if m >= params['min_member_frontage_m']}
        corridor_m = sum(R[r]['length_m'] for r in reaches)
        if len(members) < params['min_parcels'] or corridor_m < params['min_corridor_m']:
            continue
        gap_m = sum(R[r]['length_m'] for r in gaps)
        gap_parcels = sorted({pid for r in gaps for pid, _ in by_reach.get(r, [])
                              if pid not in members and not P[pid]['protected']})
        anchors = sorted({pid for r in reaches for pid, _ in by_reach.get(r, [])
                          if P[pid]['protected']})
        names = sorted({R[r]['name'] for r in reaches if R[r]['name']},
                       key=lambda n: -sum(R[r]['length_m'] for r in reaches if R[r]['name'] == n))
        t, nearest = thp_threat(members, P)
        s, _, protected_names = strategic(members, P)
        continuity = corridor_m / (corridor_m + gap_m)
        parts = {
            'importance': round(0.5 * ramp(corridor_m, 1000, 8000) + 0.5 * continuity, 3),
            'threat': round(t, 3),
            'strategic': round(max(s, 1.0 if anchors else 0.0), 3),
            'readiness': round(readiness(members, interest), 3),
        }
        creek = names[0] if names else 'unnamed creek'
        reason = f"{len(members)} parcels hold {miles(corridor_m)} mi of {creek}"
        if len(names) > 1:
            reason += f" and {len(names) - 1} tributar{'y' if len(names) == 2 else 'ies'}"
        if anchors:
            reason += f"; {len(anchors)} already-protected parcel{'s' if len(anchors) > 1 else ''} on the corridor"
        if protected_names:
            reason += f"; borders {', '.join(protected_names[:2])}"
        if gaps:
            reason += f"; {len(gap_parcels)} gap parcel{'s' if len(gap_parcels) != 1 else ''} ({round(gap_m)} m uncovered)"
        clusters.append({'members': sorted(members), 'reaches': sorted(reaches),
                         'gap_reaches': sorted(gaps), 'gaps': gap_parcels,
                         'anchors': anchors, 'corridor_m': round(corridor_m),
                         'gap_m': round(gap_m), 'acres': round(sum(P[p]['acres'] for p in members), 1),
                         'parts': parts, 'score': combine(parts), 'reason': reason})
    return _finish(clusters)


def riparian_corridor(graph, interest=None, params=RIPARIAN):
    interest = interest or {}
    P = graph['parcels']
    eligible, why = eligible_set(P, interest, params)
    clusters = _riparian_clusters(graph, interest, eligible, params)

    # Leave-one-out: rerun without each member and see what happens to its corridor.
    keystones = {}
    for c in clusters:
        c['keystones'] = {}
        for p in c['members']:
            after = _riparian_clusters(graph, interest, eligible - {p}, params)
            rest = set(c['members']) - {p}
            overlapping = [a for a in after if rest & set(a['members'])]
            if not overlapping:
                keystones[p] = {'kind': 'parcel', 'type': 'critical', 'cluster': c['id'],
                                'reason': f"Without it, corridor #{c['id']} no longer qualifies"}
            elif (len(overlapping) >= 2
                  and max(a['corridor_m'] for a in overlapping) < params['bridge_share'] * c['corridor_m']):
                longest = max(a['corridor_m'] for a in overlapping)
                keystones[p] = {'kind': 'parcel', 'type': 'bridge', 'cluster': c['id'],
                                'reason': f"Without it, corridor #{c['id']} splits; the longest piece "
                                          f"is {miles(longest)} of {miles(c['corridor_m'])} mi"}
            if p in keystones:
                c['keystones'][p] = keystones[p]['type']
        for p in c['gaps']:
            keystones.setdefault(p, {'kind': 'parcel', 'type': 'gap', 'cluster': c['id'],
                                     'reason': f"Its creek frontage is a gap in corridor #{c['id']} "
                                               f"({why[p] or 'not enough frontage'})"})
    return _result(P, eligible, why, clusters, keystones, riparian_node_score)


# ---------------------------------------------------------------------------
# Shared egress / road association
# ---------------------------------------------------------------------------

EXIT = 'EXIT'


def road_dominators(graph):
    """For each road segment, its chain of dominating segments, nearest first.

    Segment S dominates segment T if every route from T to any exit passes
    through S. Roads become a graph of junction nodes and segment nodes (so a
    segment can dominate); every exit junction links to one EXIT root, and
    networkx's immediate dominators from that root give a tree. Segments not
    connected to any exit are left out.
    """
    roads = graph['roads']
    G = nx.Graph()
    for sid, seg in roads.items():
        a, b = seg['ends']
        G.add_edge(('n', a), ('s', sid))
        G.add_edge(('s', sid), ('n', b))
    for node in graph['exits']:
        G.add_edge(EXIT, ('n', node))
    if EXIT not in G:
        return {}
    D = G.to_directed()
    idom = nx.immediate_dominators(D, EXIT)
    chains = {}
    for sid in roads:
        node = ('s', sid)
        if node not in idom:
            continue
        chain = []
        while node != EXIT:
            if node[0] == 's':
                chain.append(node[1])
            node = idom[node]
        chains[sid] = chain
    return chains


def road_label(sid, roads):
    """'Thomas Rd', or 'a private road off Salmon Creek Rd' for an unnamed one."""
    seg = roads[sid]
    kind = (seg['functional'] or 'unclassified').lower()
    kind = 'private' if kind == 'private' else kind
    if seg['name']:
        return f"{seg['name']} ({kind})"
    joins = sorted({other['name'] for other in roads.values()
                    if other['name'] and set(other['ends']) & set(seg['ends'])})
    article = 'an' if kind[0] in 'aeiou' else 'a'
    return f"{article} {kind} road off {joins[0]}" if joins else f"an unnamed {kind} road"


def egress_node_score(p):
    return round(0.5 * ramp(p['building_count'], 0, 3) + 0.5 * ramp(p['canopy_pct'], 30, 85), 3)


def shared_egress(graph, interest=None, params=EGRESS):
    """Parcels grouped by the non-county road segment nearest the exit that
    every route out of their road passes through: the entrance to a private
    road system. That segment is the cluster's keystone."""
    interest = interest or {}
    P, roads = graph['parcels'], graph['roads']
    eligible, why = eligible_set(P, interest, params)
    chains = road_dominators(graph)

    # A parcel's own segment is a bottleneck only if it dead-ends; on a
    # through segment the parcel can leave either way.
    degree = {}
    for seg in roads.values():
        for node in seg['ends']:
            degree[node] = degree.get(node, 0) + 1
    exits = set(graph['exits'])

    def dead_end(sid):
        return any(degree[n] == 1 and n not in exits for n in roads[sid]['ends'])

    behind = {}
    for pid in eligible:
        chain = chains.get(P[pid]['road'])
        if chain is None:
            why[pid] = why[pid] or 'road has no mapped route out'
            continue
        if not dead_end(chain[0]):
            chain = chain[1:]
        entrance = None
        for sid in chain:            # nearest the parcel first, so the last hit is nearest the exit
            if not roads[sid]['county']:
                entrance = sid
        if entrance is not None:
            behind.setdefault(entrance, set()).add(pid)

    clusters, keystones = [], {}
    for sid, members in behind.items():
        if len(members) < params['min_parcels']:
            continue
        # Road behind the entrance: every segment it dominates.
        system = [s for s, chain in chains.items() if sid in chain]
        system_m = sum(roads[s]['length_m'] for s in system)
        buildings = sum(P[p]['building_count'] for p in members)
        canopy = sum(P[p]['canopy_pct'] for p in members) / len(members)
        parts = {
            'importance': round(0.5 * ramp(buildings, 0, 25) + 0.5 * ramp(len(members), 3, 30), 3),
            'threat': round(0.5 * ramp(system_m, 0, 6000) + 0.5 * ramp(canopy, 40, 85), 3),
            'strategic': 0.0,
            'readiness': round(readiness(members, interest), 3),
        }
        reason = (f"{len(members)} parcels ({buildings} building{'s' if buildings != 1 else ''}) "
                  f"get out only through {road_label(sid, roads)}; "
                  f"{system_m / 1000:.1f} km of road behind it")
        clusters.append({'members': sorted(members), 'entrance': sid, 'system': sorted(system),
                         'system_m': round(system_m), 'buildings': buildings,
                         'acres': round(sum(P[p]['acres'] for p in members), 1),
                         'parts': parts, 'score': combine(parts, params['weights']), 'reason': reason})
    _finish(clusters)
    for c in clusters:
        keystones[c['entrance']] = {
            'kind': 'road', 'type': 'bottleneck', 'cluster': c['id'],
            'reason': f"Every route out for egress cluster #{c['id']} ({len(c['members'])} parcels, "
                      f"{c['buildings']} buildings) passes through this segment"}
        c['keystones'] = {c['entrance']: 'bottleneck'}
    return _result(P, eligible, why, clusters, keystones, egress_node_score)


# layer name -> (title, function)
LENSES = {
    'land_forest': ('Working-forest easement (option 7)', working_forest),
    'land_riparian': ('Riparian corridor easement (option 8)', riparian_corridor),
    'land_burn': ('Prescribed burn / grazing', burn_grazing),
    'land_egress': ('Shared egress / road association', shared_egress),
}
