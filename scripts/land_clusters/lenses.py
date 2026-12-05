"""Land-protection clusters prototype, step 2: two lenses over the parcel graph.

One-off prototype (documents/development/atlas-clustering-design.md §10.1).
Pure Python + networkx, so it can be tested without geopandas.

`graph` is the dict build_graph.py writes:
    parcels       {pid: {acres, canopy_pct, building_count, creek_frontage_m,
                         thp_dist_m, adjoins_protected_m, adjoins_protected,
                         protected}}
    parcel_edges  [[pid, pid, shared_m], ...]
    fronts        [[pid, reach_id, length_m], ...]
    reaches       {reach_id: {length_m, name}}
    reach_edges   [[reach_id, reach_id], ...]
`interest` is {pid: level}, level one of INTEREST_VALUE's keys.

Each lens returns {'clusters': [...], 'parcels': {pid: {...}}}, clusters sorted
best first, ids 1..n in that order.
"""
import math

import networkx as nx

INTEREST_VALUE = {'committed': 1.0, 'interested': 0.7, 'contacted': 0.3,
                  'not_contacted': 0.0, 'unknown': 0.0, 'declined': 0.0}

WEIGHTS = {'importance': 0.3, 'threat': 0.3, 'strategic': 0.3, 'readiness': 0.1}

# Option 7: working-forest easement (Forest Legacy style)
O7 = {
    'min_canopy': 50, 'min_acres': 10,
    'min_parcels': 3, 'min_cluster_acres': 150,
    'max_parcels': 30,          # bigger components are split (Louvain)
    'bridge_share': 0.75,       # a split only counts if the largest piece keeps less than this
    'louvain_resolution': 1.0, 'seed': 1,
}

# Option 8: riparian / forever-wild creek corridor
O8 = {
    'min_canopy': 40, 'min_acres': 2,
    'min_member_frontage_m': 30,  # a member must hold at least this much creek
    'good_coverage': 0.5,         # share of a reach held by eligible or protected land
    'max_gap_m': 400,             # longest run of uncovered reaches bridged
    'min_parcels': 3, 'min_corridor_m': 1500,
    'bridge_share': 0.75,
}


def ramp(x, lo, hi):
    """x mapped linearly onto 0..1 between lo and hi, clamped."""
    if x is None:
        return 0.0
    return max(0.0, min(1.0, (x - lo) / (hi - lo)))


def log_ramp(x, lo, hi):
    return ramp(math.log(max(x, 1e-9)), math.log(lo), math.log(hi))


def readiness(members, interest):
    if not members:
        return 0.0
    return sum(INTEREST_VALUE.get(interest.get(p, 'unknown'), 0.0) for p in members) / len(members)


def threat(members, P):
    """Near a filed THP = high threat."""
    nearest = min(P[p]['thp_dist_m'] for p in members)
    return 1.0 - ramp(nearest, 500, 8000), nearest


def strategic(members, P):
    total = sum(P[p]['adjoins_protected_m'] for p in members)
    names = sorted({n for p in members for n in P[p]['adjoins_protected']})
    return ramp(total, 0, 3000), total, names


def combine(parts):
    return round(sum(WEIGHTS[k] * parts[k] for k in WEIGHTS), 3)


def miles(m):
    return round(m / 1609.344, 1)


def _finish(clusters):
    """Sort best first, number 1..n."""
    clusters.sort(key=lambda c: -c['score'])
    for i, c in enumerate(clusters, 1):
        c['id'] = i
    return clusters


# ---------------------------------------------------------------------------
# Option 7: working-forest easement
# ---------------------------------------------------------------------------

def o7_eligible(pid, P, interest, params=O7):
    p = P[pid]
    return (not p['protected']
            and interest.get(pid) != 'declined'
            and (p['canopy_pct'] or 0) >= params['min_canopy']
            and p['acres'] >= params['min_acres'])


def o7_node_score(p):
    return round(0.4 * ramp(p['canopy_pct'], 50, 85)
                 + 0.4 * log_ramp(max(p['acres'], 1), 10, 500)
                 + 0.2 * (1.0 if p['adjoins_protected_m'] > 0 else 0.0), 3)


def _o7_groups(G, params):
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


def o7_meets(members, P, params=O7):
    return (len(members) >= params['min_parcels']
            and sum(P[p]['acres'] for p in members) >= params['min_cluster_acres'])


def o7_cluster(members, P, interest):
    acres = sum(P[p]['acres'] for p in members)
    frontage = sum(P[p]['creek_frontage_m'] for p in members)
    t, nearest = threat(members, P)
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


def working_forest(graph, interest=None, params=O7):
    interest = interest or {}
    P = graph['parcels']
    eligible = {pid for pid in P if o7_eligible(pid, P, interest, params)}
    G = nx.Graph()
    G.add_nodes_from(eligible)
    G.add_edges_from((a, b, {'shared_m': m}) for a, b, m in graph['parcel_edges']
                     if a in eligible and b in eligible)

    clusters = [o7_cluster(g, P, interest) for g in _o7_groups(G, params)
                if o7_meets(g, P, params)]
    _finish(clusters)

    member_of = {p: c['id'] for c in clusters for p in c['members']}
    keystones = {}
    for c in clusters:
        sub = G.subgraph(c['members'])
        cut = set(nx.articulation_points(sub))
        for p in c['members']:
            rest = set(c['members']) - {p}
            if not o7_meets(rest, P, params):
                keystones[p] = 'critical'
            elif p in cut:
                # A cut vertex only matters if it splits off a real share of the land.
                pieces = nx.connected_components(sub.subgraph(rest))
                largest = max(sum(P[q]['acres'] for q in piece) for piece in pieces)
                if largest < params['bridge_share'] * c['acres']:
                    keystones[p] = 'bridge'
        c['keystones'] = {p: keystones[p] for p in c['members'] if p in keystones}

    # Catalysts: non-members touching two or more clusters.
    full = nx.Graph()
    full.add_edges_from((a, b) for a, b, _ in graph['parcel_edges'])
    for pid in P:
        if pid in member_of or pid not in full or P[pid]['protected']:
            continue
        touching = {member_of[n] for n in full.neighbors(pid) if n in member_of}
        if len(touching) >= 2:
            keystones[pid] = 'gap'
            for cid in touching:
                clusters[cid - 1].setdefault('gaps', []).append(pid)

    parcels = {pid: {'score': o7_node_score(P[pid]) if pid in eligible else 0.0,
                     'eligible': pid in eligible,
                     'cluster': member_of.get(pid),
                     'keystone': keystones.get(pid, '')} for pid in P}
    return {'clusters': clusters, 'parcels': parcels}


# ---------------------------------------------------------------------------
# Option 8: riparian corridor
# ---------------------------------------------------------------------------

def o8_eligible(pid, P, interest, params=O8):
    p = P[pid]
    return (not p['protected']
            and interest.get(pid) != 'declined'
            and (p['canopy_pct'] or 0) >= params['min_canopy']
            and p['acres'] >= params['min_acres'])


def o8_node_score(p):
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


def _o8_clusters(graph, interest, eligible, params):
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
        t, nearest = threat(members, P)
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


def riparian_corridor(graph, interest=None, params=O8, keystones=True):
    interest = interest or {}
    P = graph['parcels']
    eligible = {pid for pid in P if o8_eligible(pid, P, interest, params)}
    clusters = _o8_clusters(graph, interest, eligible, params)
    member_of = {p: c['id'] for c in clusters for p in c['members']}

    marks = {}
    if keystones:
        # Leave-one-out: rerun without each member and see what happens to
        # the corridor it was in.
        for c in clusters:
            c['keystones'] = {}
            for p in c['members']:
                after = _o8_clusters(graph, interest, eligible - {p}, params)
                rest = set(c['members']) - {p}
                overlapping = [a for a in after if rest & set(a['members'])]
                if not overlapping:
                    marks[p] = c['keystones'][p] = 'critical'
                elif (len(overlapping) >= 2
                      and max(a['corridor_m'] for a in overlapping)
                      < params['bridge_share'] * c['corridor_m']):
                    marks[p] = c['keystones'][p] = 'bridge'
            for p in c['gaps']:
                marks.setdefault(p, 'gap')

    parcels = {pid: {'score': o8_node_score(P[pid]) if pid in eligible else 0.0,
                     'eligible': pid in eligible,
                     'cluster': member_of.get(pid),
                     'keystone': marks.get(pid, '')} for pid in P}
    return {'clusters': clusters, 'parcels': parcels}


LENSES = {
    'o7': ('Working-forest easement (option 7)', working_forest),
    'o8': ('Riparian corridor easement (option 8)', riparian_corridor),
}
