"""Checks every active atlas's source config must pass.

One function, used by ``tests/test_json_configs.py`` for the repo copies and by
``scripts/atlas_config.py push`` before a config is written to S3 — so the
rules cannot drift between "what the tests check" and "what can be deployed".

Stdlib only: it runs in the local test environment and in the Lambda image.
"""
import json
from pathlib import Path

# Atlases kept current, migrated at cutover, and checked by the tests. The rest
# on the box (samuelsloop, layt1, king_range_hike, wildwood, ft*,
# south_fork_eel_2026_10_02, backups) are abandoned and not seeded (decided
# 2026-11-17); so are mather, isf_920, laytonville and cahto_creek_ranch
# (dropped 2026-11-19). The EBS snapshots keep them all.
ACTIVE_ATLASES = [
    'scvfd', 'kennedy', 'westport', 'fhe', 'gilhamhike', 'king_range', 'napachar',
    'south_fork_eel', 'abi_demo', 'mineralkinsey', 'nfsc_refugia', 'angelo',
    'sherwood_ranch', 'grange',
]

# Outlets whose page fetches its layers in the browser, so every layer they
# list must be in the public mirror (atlas_store.CLIENT_FETCHED_OUTLETS).
PUBLIC_MAP_OUTLETS = ('webmap', '3dview')

# Outlets every atlas is expected to say who may see. One that declares no
# access is not published (#175), so a missing value would quietly take it offline.
MUST_DECLARE_ACCESS = ('console',) + PUBLIC_MAP_OUTLETS


def load_shared(config_dir) -> dict:
    """The shared templates the checks resolve `layer_def`/`config_def` against."""
    config_dir = Path(config_dir)
    with open(config_dir / 'shared_layers_config.json') as f:
        layers = json.load(f)
    with open(config_dir / 'shared_outlets_config.json') as f:
        outlets = json.load(f)
    return {'layers': layers, 'outlets': outlets}


def resolve_shared(table: dict, name: str, ref_key: str) -> dict:
    """A shared template with what it extends merged in, as a new dict.

    A shared template may name another in the same file with ``ref_key``
    (``layer_def`` in shared_layers_config.json, ``config_def`` in the asset
    files): the base is copied, then the template's own keys override it,
    top-level only, as an atlas's overrides do. So ``roads_banded`` is
    ``{"layer_def": "roads", "paint": …}``, not a copy of ``roads``.
    Raises KeyError for an unknown name or a cycle.
    """
    import copy
    seen = []
    chain = []
    while name is not None:
        if name in seen:
            raise KeyError(f"shared templates extend each other in a cycle: {' -> '.join(seen + [name])}")
        if name not in table:
            raise KeyError(name)
        seen.append(name)
        template = table[name]
        chain.append(template)
        name = template.get(ref_key) if isinstance(template, dict) else None
    merged = {}
    for template in reversed(chain):
        merged.update(copy.deepcopy({k: v for k, v in template.items()
                                     if k not in (ref_key, '_comment')}))
    return merged


def layer_access(layer: dict, shared_layers: dict):
    """A layer's declared access, from itself or its shared `layer_def`; None if neither."""
    if layer.get('access') is not None:
        return layer['access']
    if layer.get('layer_def') in shared_layers:
        return resolve_shared(shared_layers, layer['layer_def'], 'layer_def').get('access')
    return None


def outlet_access(asset: dict, shared_outlets: dict):
    """An outlet's declared access, from itself or its shared `config_def`."""
    if asset.get('access') is not None:
        return asset['access']
    if asset.get('config_def') in shared_outlets:
        return resolve_shared(shared_outlets, asset['config_def'], 'config_def').get('access')
    return None


def unpublishable_map_layers(props: dict, shared_layers: dict) -> list:
    """`outlet:layer=access` for every layer a public map loads that is not
    explicitly declared public.

    A missing `access` reads as public in atlas.py but as internal in the
    publish guardrail (#175), so the map 403s on S3 while working on the box.
    Declaring it is the only state both agree on.
    """
    layers = props.get('layers') or {}
    found = []
    for outlet in PUBLIC_MAP_OUTLETS:
        asset = (props.get('assets') or {}).get(outlet) or {}
        if 'public' not in (asset.get('access') or ['public']):
            continue
        for name in asset.get('in_layers') or []:
            layer = layers.get(name)
            if layer is None:
                continue
            access = layer_access(layer, shared_layers)
            if not access or 'public' not in access:
                found.append(f"{outlet}:{name}={access}")
    return found


# Outlet kinds another outlet may name in `in_outlets`, i.e. read at view time.
# A consumer decides what to do with each input by its kind, so an unknown kind
# is refused rather than silently ignored.
OUTLET_INPUT_KINDS = ('vector_tiles',)


def outlet_fetch_type(asset: dict, shared_outlets: dict):
    """An outlet's fetch_type, from itself or its shared `config_def`."""
    if asset.get('fetch_type') is not None:
        return asset['fetch_type']
    if asset.get('config_def') in shared_outlets:
        return resolve_shared(shared_outlets, asset['config_def'], 'config_def').get('fetch_type')
    return None


def _is_public(access) -> bool:
    return bool(access) and 'public' in access


def outlet_input_problems(props: dict, shared: dict) -> list:
    """Every reason the atlas's `in_outlets` don't hold together; [] if none.

    An input must exist and be a kind consumers can read; one consumer may not
    name two tiles outlets covering the same layer (which file would it draw?);
    and nothing may be more open than what it is built from (#228): a public
    outlet reads only public outlets, and a public tiles outlet tiles only
    public layers, because the tiles carry the layer's data.
    """
    layers = props.get('layers') or {}
    assets = props.get('assets') or {}
    shared_outlets, shared_layers = shared['outlets'], shared['layers']
    problems = []
    for name, asset in assets.items():
        inputs = asset.get('in_outlets')
        if not inputs:
            continue
        public = _is_public(outlet_access(asset, shared_outlets))
        covered = {}
        for input_name in inputs:
            source = assets.get(input_name)
            if source is None:
                problems.append(f"{name} in_outlets references undefined '{input_name}'")
                continue
            kind = outlet_fetch_type(source, shared_outlets)
            if kind not in OUTLET_INPUT_KINDS:
                problems.append(f"{name} in_outlets names '{input_name}', a {kind} outlet; "
                                f"only {', '.join(OUTLET_INPUT_KINDS)} can be read")
                continue
            if public and not _is_public(outlet_access(source, shared_outlets)):
                problems.append(f"{name} is public but reads non-public outlet '{input_name}'")
            for layer in source.get('in_layers') or []:
                if layer in covered:
                    problems.append(f"{name}: layer '{layer}' is tiled by both "
                                    f"'{covered[layer]}' and '{input_name}'")
                covered[layer] = input_name
    for name, asset in assets.items():
        if outlet_fetch_type(asset, shared_outlets) != 'vector_tiles':
            continue
        if not _is_public(outlet_access(asset, shared_outlets)):
            continue
        for layer_name in asset.get('in_layers') or []:
            layer = layers.get(layer_name)
            if layer is None and layer_name in shared_layers:
                layer = {'layer_def': layer_name}
            if layer is None:
                problems.append(f"tiles outlet '{name}' references undefined layer '{layer_name}'")
                continue
            if not _is_public(layer_access(layer, shared_layers)):
                problems.append(f"public tiles outlet '{name}' tiles non-public layer '{layer_name}'")
    return problems


# The API's path on every atlas page's own origin; see infrastructure/api.
API_PATH = '/api'


def atlas_config_problems(props: dict, shared: dict) -> list:
    """Every reason this atlas's source properties are not deployable; [] if none.

    `props` is ``features[0].properties`` of ``{atlas}.geojson``.
    """
    problems = []
    for key in ('layers_path', 'assets_path'):
        if key in props:
            problems.append(f"{key} present: active atlases are single-file")
    layers = props.get('layers')
    assets = props.get('assets')
    if not isinstance(layers, dict) or not isinstance(assets, dict):
        return problems + ["layers and assets must be inline dicts"]

    if 'console' not in assets:
        problems.append("no console asset")
    if 'html' in assets:
        problems.append("the retired html console is still an asset")
    # versioned_outlets filters the publish copy; a stale ["html", "webmap"]
    # would leave the console out (#131 C9).
    if props.get('versioned_outlets', []) != []:
        problems.append(f"versioned_outlets must be [], is {props.get('versioned_outlets')}")

    for name, asset in assets.items():
        if asset.get('config_def') != 'webmap':
            continue
        if not asset.get('show_user_location'):
            problems.append(f"{name} lacks show_user_location")
        for lname in asset.get('in_layers', []):
            if lname not in layers and lname not in shared['layers']:
                problems.append(f"{name} in_layers references undefined '{lname}'")

    # Pages call the API on their own origin (CloudFront's /api/*): an absolute
    # app_url would send a cloud page's requests to the box (task 7).
    if props.get('app_url') != API_PATH:
        problems.append(f"app_url must be {API_PATH!r}, is {props.get('app_url')!r}")

    for name in MUST_DECLARE_ACCESS:
        if name in assets and outlet_access(assets[name], shared['outlets']) is None:
            problems.append(f"outlet '{name}' declares no access, so it would not publish (#175)")

    problems += [f"public map loads a non-public layer: {x}"
                 for x in unpublishable_map_layers(props, shared['layers'])]
    problems += outlet_input_problems(props, shared)
    return problems
