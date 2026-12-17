#!/usr/bin/env python3
"""Put the 2026-12-16 road/creek look into one atlas's source config.

Zoomed out, only highways and the largest watercourses show; detail fills in as
you zoom. Highways (motorway, trunk, primary) share one width. First used on
grange, uppereelforum and bsfd; Scot approved the bands and widths.

    python3 scripts/atlas_config.py pull ATLAS -o /tmp/a.geojson
    python3 scripts/one_off/road_creek_zoom_bands.py /tmp/a.geojson /tmp/b.geojson
    python3 scripts/atlas_config.py push ATLAS /tmp/b.geojson -m "zoom bands" --rebuild

Then rebuild roads (widths are set at import) and re-materialize the webmap,
webedit and 3dview. A roads REBUILD DROPS HAND EDITS (#200): don't use this on
scvfd, kennedy or gilhamhike. It expects one `roads` layer fed by `public_roads`
(Overture) and one `creeks` layer (NHD), not split layers like south_fork_eel's.

--secondary-is-major shows secondary roads from zoom 8, for an atlas with no
highway. Any webmap without show_user_location gets it (the push check needs it;
/create atlases made before 2026-12-17 lack it). Only the changed objects are rewritten, so the rest keeps its formatting.
"""
import argparse
import copy
import json
from pathlib import Path

# A hand-drawn line has no class or visibilityfilter: treat it as mid-level.
ROAD_CLASS = ["coalesce", ["get", "class"], "residential"]
CREEK_SCALE = ["to-number", ["coalesce", ["get", "visibilityfilter"], 100000]]
WIDTHS = {"attribute": "class",
          "map": {"motorway": 11, "trunk": 11, "primary": 11, "secondary": 9, "tertiary": 7},
          "default": 4}


def road_band(classes):
    return ["match", ROAD_CLASS, classes, 1, 0]


def creek_band(scale):
    return ["case", [">=", CREEK_SCALE, scale], 1, 0]


def paints(secondary_is_major):
    highways = ["motorway", "trunk", "primary"]
    z10 = highways + ["secondary"]
    z12 = z10 + ["tertiary"]
    z13 = z12 + ["unclassified", "residential"]
    width = ["get", "vector_width"]
    return {
        "roads": {
            "line-width": ["interpolate", ["linear"], ["zoom"],
                           8, ["*", width, 0.25], 12, ["*", width, 0.5], 16, width],
            "line-opacity": ["step", ["zoom"], road_band(z10 if secondary_is_major else highways),
                             10, road_band(z10), 12, road_band(z12), 13, road_band(z13), 15, 1]},
        "creeks": {
            "line-width": ["interpolate", ["linear"], ["zoom"], 11, width, 18, ["*", width, 3]],
            "line-opacity": ["step", ["zoom"], creek_band(5000000), 10, creek_band(1000000),
                             12, creek_band(250000), 13, creek_band(100000),
                             14, creek_band(24000), 16, 1]}}


def splice(text, old, new):
    """Replace the one JSON object in `text` equal to `old`, leaving the rest alone."""
    decoder, hits = json.JSONDecoder(), []
    for start, ch in enumerate(text):
        if ch != '{':
            continue
        try:
            obj, end = decoder.raw_decode(text, start)
        except ValueError:      # a brace inside a string, e.g. {west}
            continue
        if obj == old:
            hits.append((start, end))
    if len(hits) != 1:
        raise SystemExit(f"expected one matching object, found {len(hits)}")
    start, end = hits[0]
    line = text[text.rfind('\n', 0, start) + 1:start]
    indent = ' ' * (len(line) - len(line.lstrip()))
    body = json.dumps(new, indent=4, ensure_ascii=False).replace('\n', '\n' + indent)
    return text[:start] + body + text[end:]


def apply(text, secondary_is_major=False):
    props = json.loads(text)['features'][0]['properties']
    layers = props['layers']
    if isinstance(layers, list):
        layers = {layer['name']: layer for layer in layers}
    for name, paint in paints(secondary_is_major).items():
        new = copy.deepcopy(layers[name])
        new['vis'] = {**new.get('vis', {}), "minzoom": 8, "maxzoom": 22}
        new['paint'] = {**new.get('paint', {}), **paint}
        new['label_minzoom'] = 13       # labels don't follow the bands
        text = splice(text, layers[name], new)
    inlet = props['assets']['public_roads']
    alterations = copy.deepcopy(inlet.get('alterations')
                                or (inlet.get('config') or {}).get('alterations')
                                or shared_alterations(inlet['config_def']))
    alterations['vector_width'] = WIDTHS
    text = splice(text, inlet, {**inlet, 'alterations': alterations})
    return add_show_user_location(text)


def shared_alterations(config_def):
    """The shared template's alterations, for an inlet with none of its own
    (every /create starter). An atlas's `alterations` replaces the template's
    whole block, so starting from {} would drop its canonicalize and filters."""
    path = Path(__file__).resolve().parents[2] / 'configuration' / 'shared_inlets_config.json'
    shared = json.loads(path.read_text())
    template = shared.get(config_def) or shared.get('inlets', {}).get(config_def)
    if not template or 'alterations' not in template:
        raise SystemExit(f"public_roads has no alterations, and neither has the shared '{config_def}'")
    return template['alterations']


def add_show_user_location(text):
    """Turn on show_user_location on every webmap that lacks it.

    `atlas_config.py push` refuses a config whose webmap lacks it
    (config_checks), and atlases made by /create before 2026-12-17 have
    none, because no starter set it.
    """
    for name, asset in json.loads(text)['features'][0]['properties']['assets'].items():
        if asset.get('config_def') == 'webmap' and not asset.get('show_user_location'):
            text = splice(text, asset, {**asset, 'show_user_location': True})
            print(f'  {name}: show_user_location turned on')
    return text


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('source')
    ap.add_argument('out')
    ap.add_argument('--secondary-is-major', action='store_true')
    args = ap.parse_args()
    with open(args.source) as f:
        result = apply(f.read(), args.secondary_is_major)
    with open(args.out, 'w') as f:
        f.write(result)
    print(args.out)
