#!/usr/bin/env python3
"""Put the 2026-12-16 road/creek look into one atlas's source config.

Zoomed out, only highways and the largest watercourses show; detail fills in as
you zoom. Highways (motorway, trunk, primary) share one width. First used on
grange, uppereelforum and bsfd; Scot approved the bands and widths. The values
come from the shared templates roads_banded, creeks_banded and
overture_roads_banded, which new atlases' starters use directly; this script
copies them into an older atlas's own layer and inlet entries.

    python3 scripts/atlas_config.py pull ATLAS -o /tmp/a.geojson
    python3 scripts/one_off/road_creek_zoom_bands.py /tmp/a.geojson /tmp/b.geojson
    python3 scripts/atlas_config.py push ATLAS /tmp/b.geojson -m "zoom bands" --rebuild

Then rebuild roads (widths are set at import) and re-materialize the webmap,
webedit and 3dview. A roads REBUILD DROPS HAND EDITS (#200): don't use this on
scvfd, kennedy or gilhamhike. It expects one `roads` layer fed by `public_roads`
(Overture) and one `creeks` layer (NHD), not split layers like south_fork_eel's.

--county-roads is for an atlas whose roads are the Humboldt County (HumTrans)
data, like scvfd: those have no `class`, so the bands and widths go by the
county's FUNCTIONAL field. It changes only the layers' style, never the roads
inlet, so it needs NO ROADS REBUILD and hand edits stay.

--label-minzoom LAYER=ZOOM (repeatable) starts another layer's labels at that
zoom, e.g. buildings=13 for house numbers.

--secondary-is-major shows secondary roads from zoom 8, for an atlas with no
highway. Any webmap without show_user_location gets it (the push check needs it;
/create atlases made before 2026-12-17 lack it). Only the changed objects are rewritten, so the rest keeps its formatting.
"""
import argparse
import copy
import json
from pathlib import Path

CONFIG_DIR = Path(__file__).resolve().parents[2] / 'configuration'

# The values live in the shared templates the starters use (roads_banded,
# creeks_banded, overture_roads_banded), so new atlases and this script agree.
# A hand-drawn line has no class: the templates treat it as residential.
ROAD_CLASS = ["coalesce", ["get", "class"], "residential"]


# County (HumTrans) roads: the zoom each FUNCTIONAL value first shows at, and its
# width. A road with none (mostly hand-drawn) counts as a local road; a value
# not listed here shows from COUNTY_ALL_FROM. Scot approved these for scvfd.
COUNTY_CLASS = ["coalesce", ["get", "FUNCTIONAL"], "Local Roads"]
COUNTY_FROM = {"Principal Arterials": 8, "Major Collectors": 10, "Minor Collectors": 10,
               "Local Roads": 13, "Private": 13}
COUNTY_ALL_FROM = 15
COUNTY_WIDTHS = {"Principal Arterials": 11, "Major Collectors": 9, "Minor Collectors": 7}
COUNTY_DEFAULT_WIDTH = 4

# Delta archive folders whose contents never reached the layer. Applied deltas
# are in work/, so that one has to be checked.
UNAPPLIED_DIRS = ('rejected', 'discarded')


def hand_edits(delta_names):
    """The roads deltas a rebuild would drop, from paths relative to deltas/roads/."""
    return [name for name in delta_names
            if name.split('/')[0] not in UNAPPLIED_DIRS
            and not name.split('/')[-1].startswith('public_roads__')]


def _shared(name):
    return json.loads((CONFIG_DIR / name).read_text())


def road_band(classes):
    return ["match", ROAD_CLASS, classes, 1, 0]


def banded_layers():
    """{'roads': {...}, 'creeks': {...}}: the vis, paint and label_minzoom the
    banded templates add on top of the plain roads and creeks."""
    layers = _shared('shared_layers_config.json')
    return {name: {k: copy.deepcopy(layers[f'{name}_banded'][k])
                   for k in ('vis', 'paint', 'label_minzoom')}
            for name in ('roads', 'creeks')}


def widths():
    return copy.deepcopy(_shared('shared_inlets_config.json')
                         ['overture_roads_banded']['alterations']['vector_width'])


def paints(secondary_is_major):
    """The paint for roads and creeks; secondary roads also show from zoom 8
    when the atlas has no highway."""
    result = {name: banded['paint'] for name, banded in banded_layers().items()}
    if secondary_is_major:
        step = result['roads']['line-opacity']
        step[2] = road_band(["motorway", "trunk", "primary", "secondary"])
    return result


def county_roads_paint():
    """The roads paint, by the county's FUNCTIONAL field instead of `class`."""
    opacity = ["step", ["zoom"]]
    for i, zoom in enumerate(sorted(set(COUNTY_FROM.values()))):
        shown = [name for name, start in COUNTY_FROM.items() if start <= zoom]
        opacity += ([] if i == 0 else [zoom]) + [["match", COUNTY_CLASS, shown, 1, 0]]
    opacity += [COUNTY_ALL_FROM, 1]
    width = ["match", COUNTY_CLASS]
    for name, value in COUNTY_WIDTHS.items():
        width += [name, value]
    width.append(COUNTY_DEFAULT_WIDTH)

    def with_width(expression):
        if expression == ["get", "vector_width"]:
            return copy.deepcopy(width)
        if isinstance(expression, list):
            return [with_width(part) for part in expression]
        return expression
    return {'line-width': with_width(banded_layers()['roads']['paint']['line-width']),
            'line-opacity': opacity}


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


def apply(text, secondary_is_major=False, county_roads=False, label_minzooms=None):
    props = json.loads(text)['features'][0]['properties']
    layers = props['layers']
    if isinstance(layers, list):
        layers = {layer['name']: layer for layer in layers}
    banded = banded_layers()
    layer_paints = paints(secondary_is_major)
    if county_roads:
        layer_paints['roads'] = county_roads_paint()
    for name, paint in layer_paints.items():
        new = copy.deepcopy(layers[name])
        new['vis'] = {**new.get('vis', {}), **banded[name]['vis']}
        new['paint'] = {**new.get('paint', {}), **paint}
        new['label_minzoom'] = banded[name]['label_minzoom']   # labels don't follow the bands
        text = splice(text, layers[name], new)
    for name, zoom in (label_minzooms or {}).items():
        text = splice(text, layers[name], {**layers[name], 'label_minzoom': zoom})
    if county_roads:
        return add_show_user_location(text)
    inlet = props['assets']['public_roads']
    alterations = copy.deepcopy(inlet.get('alterations')
                                or (inlet.get('config') or {}).get('alterations')
                                or shared_alterations(inlet['config_def']))
    alterations['vector_width'] = widths()
    text = splice(text, inlet, {**inlet, 'alterations': alterations})
    return add_show_user_location(text)


def shared_alterations(config_def):
    """The shared template's alterations, for an inlet with none of its own
    (every /create starter). An atlas's `alterations` replaces the template's
    whole block, so starting from {} would drop its canonicalize and filters."""
    shared = _shared('shared_inlets_config.json')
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
    ap.add_argument('--county-roads', action='store_true')
    ap.add_argument('--label-minzoom', action='append', default=[], metavar='LAYER=ZOOM')
    args = ap.parse_args()
    label_minzooms = {name: int(zoom) for name, zoom in (v.split('=') for v in args.label_minzoom)}
    with open(args.source) as f:
        result = apply(f.read(), args.secondary_is_major, args.county_roads, label_minzooms)
    with open(args.out, 'w') as f:
        f.write(result)
    print(args.out)
