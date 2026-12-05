#!/usr/bin/env python3
"""Land-protection clusters prototype, step 3: run the lenses, write the layers.

    .venv/bin/python3 scripts/land_clusters/run.py WORK [--interest interest_FAKE.csv]

Reads WORK/graph.json, parcels_base.geojson and roads_base.geojson (from
build_graph.py) and writes, in WORK:

    land_parcels.geojson          every parcel with its shared attributes
    {lens}.geojson                every parcel, that lens's results and paint values
    {lens}_keystones.geojson      keystone outlines (parcel boundaries or road segments)
    clusters.json                 everything, for reading

Lens layer names are lenses.LENSES's keys (land_forest, land_riparian, ...).
"""
import argparse
import csv
import json
from pathlib import Path

from shapely.geometry import mapping, shape

import lenses

# Categorical cluster colors, by cluster id.
PALETTE = ['#e41a1c', '#377eb8', '#ff7f00', '#984ea3', '#a65628', '#f781bf',
           '#1b9e77', '#d95f02', '#7570b3', '#e7298a', '#66a61e', '#e6ab02']
NO_CLUSTER = '#9e9e9e'
PROTECTED = '#1b5e20'
# Cluster score bands, by rank within the lens: top third, middle, bottom.
BANDS = [('High', 0.8), ('Medium', 0.5), ('Low', 0.22)]
KEYSTONE_LINE = {'critical': ('#000000', 4), 'bridge': ('#000000', 3),
                 'gap': ('#d500f9', 3), 'bottleneck': ('#ff1744', 7)}


def load_interest(path):
    if not path:
        return {}
    with open(path) as f:
        return {row['pid']: row['interest'] for row in csv.DictReader(f)}


def bands(clusters):
    """{cluster id: (band, opacity)} by rank: thirds of the lens's clusters."""
    n = len(clusters)
    return {c['id']: BANDS[min(2, (c['id'] - 1) * 3 // n)] for c in clusters} if n else {}


def shared_props(pid, node, interest, faked):
    props = {
        'pid': pid,
        'acres': node['acres'],
        'canopy_pct': node['canopy_pct'],
        'building_count': node['building_count'],
        'creek_frontage_m': node['creek_frontage_m'],
        'thp_dist_m': node['thp_dist_m'],
        'adjoins_protected': ', '.join(node['adjoins_protected']),
        'protected': (f"{node['protected']['protection']}: {node['protected']['name']}"
                      if node['protected'] else ''),
        'interest': interest.get(pid, 'unknown'),
    }
    if faked:
        props['interest_note'] = 'FAKE interest data for the prototype'
    return props


def lens_props(pid, node, out, band_of, clusters):
    r = out['parcels'][pid]
    cid = r['cluster']
    if node['protected']:
        color, opacity, band = PROTECTED, 0.35, ''
    elif cid:
        band, opacity = band_of[cid]
        color = PALETTE[(cid - 1) % len(PALETTE)]
    elif r['eligible']:
        color, opacity, band = NO_CLUSTER, 0.12, ''
    else:
        color, opacity, band = NO_CLUSTER, 0.0, ''
    c = clusters.get(cid)
    return {
        'pid': pid,
        'acres': node['acres'],
        'interest': None,             # filled by caller
        'cluster': cid or '',
        'band': band,
        'cluster_score': c['score'] if c else '',
        'parcel_score': r['score'],
        'keystone': r['keystone'],
        'reason': c['reason'] if c else '',
        'excluded_by': r['excluded_by'],
        'color': color,
        'opacity': opacity,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('work')
    ap.add_argument('--interest')
    args = ap.parse_args()
    work = Path(args.work)

    graph = json.loads((work / 'graph.json').read_text())
    P = graph['parcels']
    interest = load_interest(args.interest)
    parcel_geoms = {f['properties']['pid']: f['geometry']
                    for f in json.loads((work / 'parcels_base.geojson').read_text())['features']}
    road_geoms = {f['properties']['sid']: f['geometry']
                  for f in json.loads((work / 'roads_base.geojson').read_text())['features']}

    def fc(features):
        return {'type': 'FeatureCollection', 'features': features}

    base = [{'type': 'Feature', 'geometry': parcel_geoms[pid],
             'properties': shared_props(pid, P[pid], interest, bool(args.interest))} for pid in P]
    (work / 'land_parcels.geojson').write_text(json.dumps(fc(base)))

    results = {}
    for layer, (title, fn) in lenses.LENSES.items():
        out = fn(graph, interest)
        results[layer] = out
        clusters = {c['id']: c for c in out['clusters']}
        band_of = bands(out['clusters'])
        print(f"\n== {layer}: {title} — {len(out['clusters'])} clusters, "
              f"{len(out['keystones'])} keystones")
        for c in out['clusters']:
            print(f"  #{c['id']:>2} {band_of[c['id']][0]:<6} {c['score']:.2f}  "
                  f"members {len(c['members']):>2}  keystones {len(c.get('keystones', {}))}  {c['reason']}")

        features = []
        for pid in P:
            props = lens_props(pid, P[pid], out, band_of, clusters)
            props['interest'] = interest.get(pid, 'unknown')
            features.append({'type': 'Feature', 'geometry': parcel_geoms[pid], 'properties': props})
        (work / f'{layer}.geojson').write_text(json.dumps(fc(features)))

        lines = []
        for kid, k in out['keystones'].items():
            if k['kind'] == 'parcel':
                geom = mapping(shape(parcel_geoms[kid]).boundary)
                label = kid
            else:
                geom = road_geoms[kid]
                label = graph['roads'][kid]['name'] or kid
            color, width = KEYSTONE_LINE[k['type']]
            lines.append({'type': 'Feature', 'geometry': geom, 'properties': {
                'name': label, 'keystone': k['type'], 'cluster': k['cluster'],
                'reason': k['reason'],
                'interest': interest.get(kid, 'unknown') if k['kind'] == 'parcel' else '',
                'line_color': color, 'vector_width': width}})
        (work / f'{layer}_keystones.geojson').write_text(json.dumps(fc(lines)))

    (work / 'clusters.json').write_text(json.dumps(results, indent=1))
    print(f"\nwrote land_parcels + {len(results)} lens layers and keystone layers in {work}")


if __name__ == '__main__':
    main()
