"""The ``vector_tiles`` outlet: each of its layers as a PMTiles archive.

Layers stay GeoJSON; this is a display product built from them, like a PDF.
For every name in the outlet's ``in_layers`` it runs tippecanoe on
``layers/{layer}/{layer}.geojson`` and writes ``outlets/{outlet}/{layer}.pmtiles``
with one source-layer, named after the layer.

A map outlet opts in by naming this outlet in its ``in_outlets``
(``map_style.tiled_layers``); ``outlets.webmap_json`` then draws the covered
layers from these files instead of loading their GeoJSON.

Tiling settings are per layer. The shared ``vector_tiles`` template carries
``default_layer_settings`` for the common layer names; an atlas sets
``layer_settings`` on its asset. Both are ``{layer: {key: value}}`` with
``"*"`` for every layer, and they merge key by key, so an atlas changes one
setting without restating the rest (a top-level override replaces a
template's key whole, hence two keys). Keys:

* ``minzoom``/``maxzoom`` — zooms tiled. MapLibre overzooms past ``maxzoom``,
  so 14 is plenty for parcels and buildings.
* ``attributes`` — properties kept (``-y``); ``[]`` keeps none, absent keeps all.
* ``filter`` — a tippecanoe feature filter (``-j``); ``$zoom`` lets it keep
  fewer features zoomed out.
* ``drop_densest`` — ``--drop-densest-as-needed`` (thins points/lines/small
  polygons when a tile is too big). Leave off for parcels: it leaves holes.
* ``shared_borders`` — ``--detect-shared-borders``: neighbouring polygons are
  simplified identically, so no slivers between parcels.
* ``simplification`` — tippecanoe's ``--simplification`` factor.
* ``no_size_limit`` — ``--no-feature-limit --no-tile-size-limit``, for layers
  that must not lose features (parcels).

Needs the tippecanoe binary (built into the worker image), so the outlet is
``runs_on: box`` and this module is lazy (``atlas.LAZY_MATERIALIZER_MODULES``).
"""
import json
import logging
import shutil
import subprocess
from pathlib import Path

import versioning

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS = {'minzoom': 0, 'maxzoom': 14}


def _field(outlet: dict, key: str):
    value = (outlet.get('config') or {}).get(key)
    return value if value is not None else outlet.get(key)


def layer_settings(outlet: dict, layer: str) -> dict:
    """One layer's tiling settings: the template's ``"*"`` and layer entries,
    then the atlas's ``"*"`` and layer entries, key by key."""
    settings = dict(DEFAULT_SETTINGS)
    for table in (_field(outlet, 'default_layer_settings'), _field(outlet, 'layer_settings')):
        table = table or {}
        settings.update(table.get('*') or {})
        settings.update(table.get(layer) or {})
    return settings


def tippecanoe_args(layer: str, src: Path, dst: Path, settings: dict) -> list:
    """The tippecanoe command line for one layer."""
    args = ['tippecanoe', '--force', '--quiet', '-o', str(dst), '-l', layer,
            '-Z', str(settings['minzoom']), '-z', str(settings['maxzoom'])]
    attributes = settings.get('attributes')
    if attributes is not None:
        if attributes:
            for name in attributes:
                args += ['-y', name]
        else:
            args.append('-X')
    if settings.get('filter'):
        args += ['-j', json.dumps({layer: settings['filter']})]
    if settings.get('drop_densest'):
        args.append('--drop-densest-as-needed')
    if settings.get('shared_borders'):
        args.append('--detect-shared-borders')
    if 'simplification' in settings:
        args += ['--simplification', str(settings['simplification'])]
    if settings.get('no_size_limit'):
        args += ['--no-feature-limit', '--no-tile-size-limit']
    args.append(str(src))
    return args


def outlet_vector_tiles(config: dict, outlet_name: str) -> Path:
    """Tile every ``in_layers`` layer into ``outlets/{outlet_name}/``.

    A layer with no GeoJSON (never refreshed) is skipped with a warning, and
    its old archive removed so the outlet never serves stale tiles for it.
    Files for layers no longer listed are removed too.
    """
    if shutil.which('tippecanoe') is None:
        raise RuntimeError("tippecanoe is not installed; vector_tiles runs on the render worker (runs_on: box)")
    outlet = config['assets'][outlet_name]
    layers = _field(outlet, 'in_layers') or []
    out_dir = versioning.atlas_path(config, 'outlets') / outlet_name
    out_dir.mkdir(parents=True, exist_ok=True)

    wanted = {f"{layer}.pmtiles" for layer in layers}
    for old in out_dir.glob('*.pmtiles'):
        if old.name not in wanted:
            old.unlink()

    for layer in layers:
        src = versioning.atlas_path(config, 'layers') / layer / f"{layer}.geojson"
        dst = out_dir / f"{layer}.pmtiles"
        if not src.exists():
            logger.warning(f"vector_tiles {outlet_name}: no {src.name}, skipping {layer}")
            if dst.exists():
                dst.unlink()
            continue
        args = tippecanoe_args(layer, src, dst, layer_settings(outlet, layer))
        logger.info(f"vector_tiles {outlet_name}: {' '.join(args)}")
        result = subprocess.run(args, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"tippecanoe failed for {layer}: {result.stderr.strip()[-2000:]}")
        logger.info(f"vector_tiles {outlet_name}: {layer} -> {dst} ({dst.stat().st_size:,} bytes)")
    return out_dir


asset_methods = {
    'vector_tiles': outlet_vector_tiles,
}
