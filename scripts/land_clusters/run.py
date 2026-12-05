#!/usr/bin/env python3
"""Land-protection clusters prototype, step 3: run the lenses, write the layer.

    .venv/bin/python3 scripts/land_clusters/run.py WORK [--interest interest_FAKE.csv]

Reads WORK/graph.json and WORK/parcels_base.geojson (from build_graph.py),
writes WORK/land_parcels.geojson (every parcel, attributes plus o7_*/o8_*
results) and prints a cluster summary.
"""
import argparse
import csv
import json
from pathlib import Path

import lenses

# Categorical cluster colors, best cluster first.
PALETTE = ['#e41a1c', '#377eb8', '#ff7f00', '#984ea3', '#a65628', '#f781bf',
           '#1b9e77', '#d95f02', '#7570b3', '#e7298a', '#66a61e', '#e6ab02']
NO_CLUSTER = '#9e9e9e'
PROTECTED = '#1b5e20'
KEYSTONE_LINE = {'critical': ('#000000', 4), 'bridge': ('#000000', 3),
                 'gap': ('#d500f9', 3), '': ('#555555', 0.5)}


def load_interest(path):
    if not path:
        return {}
    with open(path) as f:
        return {row['pid']: row['interest'] for row in csv.DictReader(f)}


def style(pid, node, result, P):
    """Precomputed paint values, so the webmap's expressions are just ['get', …]."""
    cid, ks = result['cluster'], result['keystone']
    if P[pid]['protected']:
        color, opacity = PROTECTED, 0.45
    elif cid:
        color, opacity = PALETTE[(cid - 1) % len(PALETTE)], round(0.25 + 0.5 * result['score'], 2)
    else:
        color, opacity = NO_CLUSTER, round(0.05 + 0.25 * result['score'], 2)
    line_color, line_width = KEYSTONE_LINE[ks]
    return color, opacity, line_color, line_width


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('work')
    ap.add_argument('--interest')
    args = ap.parse_args()
    work = Path(args.work)

    graph = json.loads((work / 'graph.json').read_text())
    P = graph['parcels']
    interest = load_interest(args.interest)

    results = {}
    for prefix, (title, fn) in lenses.LENSES.items():
        out = fn(graph, interest)
        results[prefix] = out
        print(f"\n== {prefix}: {title} — {len(out['clusters'])} clusters")
        for c in out['clusters']:
            ks = c.get('keystones', {})
            print(f"  #{c['id']:>2} score {c['score']:.2f} {c['parts']}  "
                  f"members {len(c['members'])} keystones {ks} gaps {c.get('gaps', [])}\n"
                  f"       {c['reason']}")

    reasons = {p: {c['id']: c['reason'] for c in out['clusters']} for p, out in results.items()}
    base = json.loads((work / 'parcels_base.geojson').read_text())
    for f in base['features']:
        pid = f['properties']['pid']
        node = P[pid]
        props = {
            'pid': pid,
            'acres': node['acres'],
            'canopy_pct': node['canopy_pct'],
            'building_count': node['building_count'],
            'creek_frontage_m': node['creek_frontage_m'],
            'thp_dist_m': node['thp_dist_m'],
            'adjoins_protected_m': node['adjoins_protected_m'],
            'adjoins_protected': ', '.join(node['adjoins_protected']),
            'protected': (f"{node['protected']['protection']}: {node['protected']['name']}"
                          if node['protected'] else ''),
            'interest': interest.get(pid, 'unknown'),
        }
        if args.interest:
            props['interest_note'] = 'FAKE interest data for the prototype'
        for prefix, out in results.items():
            r = out['parcels'][pid]
            color, opacity, line_color, line_width = style(pid, node, r, P)
            props |= {
                f'{prefix}_score': r['score'],
                f'{prefix}_cluster': r['cluster'] or '',
                f'{prefix}_keystone': r['keystone'],
                f'{prefix}_reason': reasons[prefix].get(r['cluster'], ''),
                f'{prefix}_color': color,
                f'{prefix}_opacity': opacity,
                f'{prefix}_line_color': line_color,
                f'{prefix}_line_width': line_width,
            }
        f['properties'] = props
    (work / 'land_parcels.geojson').write_text(json.dumps(base))
    (work / 'clusters.json').write_text(json.dumps(results, indent=1))
    print(f"\nwrote {work / 'land_parcels.geojson'} ({len(base['features'])} parcels)")


if __name__ == '__main__':
    main()
