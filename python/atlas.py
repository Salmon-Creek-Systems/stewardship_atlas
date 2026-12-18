"""
This module provides functionality for creating and processing atlas data.
This implementation  depends on GeoJSON andDuckDB for spatial joins and data processing.
The module includes the following main functions:

- create: Create the deltas directory structure for a stewart atlas and a config file.
- new_version: Create a new version of the stewart atlas and a config file.
- asset: Create an asset for a stewart atlas and a config file.

"""
# Boring Imports
import json
import os
import re
import logging
import shutil
import copy
from datetime import datetime
from pathlib import Path


# Interesting imports
import geojson

# Our imports
import utils
import config_checks
import map_style
import layer_plans
import outlets
import vector_inlets
import raster_inlets

# Configure logging
logger = logging.getLogger(__name__)
handler = logging.StreamHandler()
handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)
logger.setLevel(logging.INFO)
from typing import List, Dict, Tuple, Any

# These are instance specific and shouldn't have defaults
# DEFAULT_DATA_ROOT = "/root/swales"
# DEFAULT_BBOX = {"north": 0, "south": 0, "east": 0, "west": 0}
# DEFAULT_SHARED_DIR = Path('/root/data')

# Load general defaults and building blocks
#DEFAULT_CONFIG = json.load(open("../configuration/default_atlas_config.json"))
DEFAULT_CONFIG = {
    "data_root": "/root/swales",
    "name": "Nameless",
    "description": "Underscripted",
    "logo": "/local/scs-smallgrass1.png",
    "dataswale": {
        "crs": "EPSG:4269",     
        "bbox": {"north": 0, "south": 0, "east": 0, "west": 0},
        "versions": [],
        "layers": []   
    }
}
DEFAULT_ROLES = {"internal": "internal","admin": "admin"}
# Materializers imported the first time an asset uses them. Two reasons: the
# QGIS, Chromium and game_kit modules need what only the box has (their assets
# carry runs_on: box), and eddies is heavy to load — the API Lambda's cold start
# is mostly reading imported modules off the image.
# tests/test_lazy_materializers.py checks this table against each module's
# asset_methods, so the two cannot drift.
LAZY_MATERIALIZER_MODULES = {
    'outlet_runbook_qgis_atlas': 'outlets_qgis_atlas',
    'qgis_gazetteer': 'outlets_qgis_atlas',
    'outlet_game_kit': 'outlets_game_kit',
    'outlet_slides': 'outlets_slides',
    'vector_tiles': 'outlets_vector_tiles',
    # eddies is lazy for load time, not because it needs the box: it pulls in
    # matplotlib, networkx, rasterio and pyproj, which the API never needs.
    # Its GDAL eddies import osgeo themselves and carry runs_on: box.
    'derived_hillshade': 'eddies',
    'gdal_contours': 'eddies',
    'contours': 'eddies',
    'h3_cells': 'eddies',
    'mask_properties': 'eddies',
    'hillshade_tiles': 'eddies',
    'terrain_rgb_tiles': 'eddies',
    'fuel_mass_landfire': 'eddies',
    'biochar_simulation': 'eddies',
    'tiff_to_cog': 'eddies',
    'terrain_rgb_tiff': 'eddies',
    'road_lrs': 'eddies',
    'road_lrs_markers': 'eddies',
    'ssurgo_enrich': 'eddies',
    'merge_h3': 'eddies',
    'h3_count': 'eddies',
    'h3_raster_stats': 'eddies',
    'dst_match_simplified': 'eddies',
    'camera_route_smooth': 'eddies',
}


class Materializers(dict):
    """fetch_type -> function; lazy entries import their module on first lookup."""

    def __init__(self, eager, lazy):
        super().__init__(eager)
        self.lazy = dict(lazy)

    def __missing__(self, fetch_type):
        module_name = self.lazy.get(fetch_type)
        if module_name is None:
            raise KeyError(fetch_type)
        import importlib
        function = importlib.import_module(module_name).asset_methods[fetch_type]
        self[fetch_type] = function
        return function

    def __contains__(self, fetch_type):
        return dict.__contains__(self, fetch_type) or fetch_type in self.lazy


DEFAULT_MATERIALIZERS = Materializers(
    outlets.asset_methods | vector_inlets.asset_methods | raster_inlets.asset_methods,
    LAZY_MATERIALIZER_MODULES)


def shared_config_directory():
    """`configuration/` in the running code checkout.

    The shared_*.json templates and the hand-maintained per-atlas GeoJSONs live
    in the repo, and the repo is code. Resolving them through the running
    process rather than through a per-atlas `app/` symlink means one answer per
    process instead of one per atlas directory.

    Computed from this file's own location — the same thing
    `versioning.atlas_path(version='app')` does, without the indirection.
    """
    return Path(__file__).parent.parent / 'configuration'


def discover_versions(config, client=None) -> List[str]:
    """Published versions of an atlas, newest first.

    Read from the atlas's STAC root Catalog, which is the index of what has
    been published. It replaces listing the swale directory for subdirectories
    holding an `atlas_config.json` — there are no version directories any more,
    and a listing could only ever have described one machine's disk.

    Fails soft: an unreachable or absent catalog reads as "no versions", which
    is the correct answer for an atlas that has never been published and a
    harmless one for a config build that cannot reach S3.
    """
    import versioning

    try:
        return versioning.published_versions(config, client=client)
    except Exception as exc:
        logger.warning(f"Could not read published versions for "
                       f"'{config.get('name')}': {exc}")
        return []


def add_htpasswds(config, path, access):
    """Add htpasswd entries for users with access to a directory.
    
    Args:
        path: Path to the directory to protect
        access: List of access levels (e.g., ['admin', 'internal'])
    """
    htpasswd_file = path / '.htpasswd'
    roles_path = Path(config['data_root']) / "roles" / f"{config['name']}_roles.json"

    if not roles_path.exists():
        logger.info(f"Creating new roles file in {roles_path}...")
        # The box always had {data_root}/roles; a fresh worker container doesn't.
        roles_path.parent.mkdir(parents=True, exist_ok=True)
        with open(roles_path, 'w') as fo:
            json.dump(DEFAULT_ROLES, fo)
    
    # Read roles from roles.json file
    with open(roles_path, 'r') as f:
        roles = json.load(f)
  
    # Add users based on access levels
    for role, role_passwd in roles.items():
        logger.debug(f"checking for {role} in {access}")
        if role in access:
            if not htpasswd_file.exists():
                cli_str = f"htpasswd -bc {htpasswd_file} {role} {role_passwd}"
            else:
                cli_str = f"htpasswd -b {htpasswd_file} {role} {role_passwd}"

            logger.debug(cli_str)
            os.system(cli_str)
            logger.debug(f"Added {role} user  to {htpasswd_file}")


def create_config(config: Dict[str, Any] = None, 
                  layers: List[Dict[str, Any]] = None, 
                  layers_path: str = None,
                  assets: Dict[str, Any] = None, 
                  assets_path: str = None,
                  data_root: str = None,
                  name: str = "Nameless",
                  admin_emails: List[str] = None,
                  bbox: Dict[str, Any] = None,
                  feature_collection: Dict[str, Any] = None) -> Dict[str, Any]:
    """
    Build an atlas configuration dict without creating directories or files.
    
    This function processes layers and assets definitions, expands config_def references,
    and returns a complete atlas configuration dictionary.
    
    Args:
        config: Base config dict to start from (defaults to DEFAULT_CONFIG copy)
        layers: List of layer definitions (alternative to layers_path)
        layers_path: Path to layers JSON file
        assets: Dict of asset definitions (alternative to assets_path)
        assets_path: Path to assets JSON file
        data_root: Root directory for atlas data
        name: Atlas name
        admin_emails: List of admin email addresses
        bbox: Bounding box dict (alternative to feature_collection)
        feature_collection: GeoJSON FeatureCollection with extent and properties
        
    Returns:
        Complete atlas configuration dictionary
    """
    if config is None:
        config = copy.deepcopy(DEFAULT_CONFIG)
    
    if admin_emails is None:
        admin_emails = []
    
    # Extract properties from feature_collection if provided
    if feature_collection:
        feature = feature_collection['features'][0]
        props = feature['properties']

        # Pass all GeoJSON properties into config; special cases below override as needed
        config.update(props)

        # bbox comes from geometry, not properties
        bbox = utils.geojson_to_bbox(feature['geometry']['coordinates'][0])

        # versioned_outlets belongs under dataswale, not at top level
        config['dataswale']['versioned_outlets'] = props.get('versioned_outlets', [])
        config.pop('versioned_outlets', None)

        # Defaults for optional fields that may be absent from the GeoJSON
        config.setdefault('base_url', f"https://fireatlas.org/{props['name']}")
        config.setdefault('app_url', "/api")   # same origin: CloudFront's /api/*
        config.setdefault('atlasappport', 443)
        config.setdefault('logo', "/local/scs-smallgrass1.png")
        config.setdefault('admin_emails', [])

        name = props['name']
        admin_emails = config['admin_emails']
    
    p = Path(data_root) / name
    
    config['data_root'] = data_root
    config['name'] = name
    config['dataswale']['bbox'] = bbox
    config['admin_emails'] = admin_emails
    
    # Published versions come from the catalog, not from the filesystem.
    config['dataswale']['versions'] = discover_versions(config)

    # Load layers and assets definitions
    if layers_path is not None:
        layers = json.load(open(layers_path))
    else:
        layers = layers or []
    
    if assets_path is not None:
        assets = json.load(open(assets_path))
    else:
        assets = assets or {}
    
    config['spreadsheets'] = {}

    p.mkdir(parents=True, exist_ok=True)

    # Shared definitions come from the *running code*, not from a per-atlas
    # `app/` symlink into a checkout on one machine (#159 task 7). A workspace
    # has no `app/` and cannot be given one — S3 has no symlinks, and the code
    # tree belongs in the image rather than in the data. `version='app'` has
    # always meant "the repo this file is in", which is the honest answer to
    # where a shared template lives, and it is what removes the class of bug
    # where a stale per-atlas checkout silently supplied a different template
    # from the one the process was running.
    shared_config_dir = shared_config_directory()
    inlets_config = json.load(open(shared_config_dir / "shared_inlets_config.json"))
    eddies_config = json.load(open(shared_config_dir / "shared_eddies_config.json"))
    outlets_config = json.load(open(shared_config_dir / "shared_outlets_config.json"))
    default_layers_config = json.load(open(shared_config_dir / "shared_layers_config.json"))

    # Combine all asset configs into one lookup
    all_configs = {**inlets_config, **eddies_config, **outlets_config}

    # Process assets with config_def support
    for asset_name, asset in assets.items():
        # name defaults to dict key; type comes from shared template after merge
        if 'name' not in asset:
            asset['name'] = asset_name

        if 'config_def' in asset:
            # Start with the base config from appropriate config file
            # A shared template may extend another (config_checks.resolve_shared).
            asset['config'] = config_checks.resolve_shared(all_configs, asset['config_def'], 'config_def')

            # Apply overrides from asset config (except config_def)
            for key, value in asset.items():
                if key != 'config':
                    asset['config'][key] = value

            # Inject type from shared template if not specified in per-atlas asset.
            # Shared configs use 'asset_type'; some older entries use 'type'.
            if 'type' not in asset:
                asset['type'] = (asset['config'].get('asset_type')
                                 or asset['config'].get('type', ''))

    # Process layers: layer_def resolves shared template; overrides applied on top
    processed_layers = []
    for layer in layers:
        if 'layer_def' in layer:
            try:
                layer_config = config_checks.resolve_shared(
                    default_layers_config, layer['layer_def'], 'layer_def')
            except KeyError:
                raise KeyError(f"layer_def '{layer['layer_def']}' not found in shared_layers_config.json")
        else:
            layer_config = {}

        for key, value in layer.items():
            if key not in ('layer_def', 'config'):
                layer_config[key] = value

        processed_layers.append(layer_config)
    
    # Set processed layers and assets in config
    config['dataswale']['layers'] = processed_layers
    config['assets'] = assets
    
    logger.info(f"Built config for {config['name']}.")
    logger.debug(f"Config: {config}")
    
    return config


def create(config: Dict[str, Any] = None, 
           layers: List[Dict[str, Any]] = None, 
           layers_path: str = None,
           assets: Dict[str, Any] = None, 
           assets_path: str = None,
           data_root: str = None,
           name: str = "Nameless",
           admin_emails: List[str] = None,
           bbox: Dict[str, Any] = None,
           feature_collection: Dict[str, Any] = None) -> Dict[str, Any]:
    """
    Create a new stewardship atlas with directory structure and config file.

    This function:
    1. Builds the config using create_config()
    2. Creates directory structure (staging/, layers/, outlets/, deltas/)
    3. Adds htpasswd files for protected directories
    4. Stores initial feature collection in layers/regions
    5. Writes atlas_config.json
    
    Args:
        config: Base config dict to start from (defaults to DEFAULT_CONFIG copy)
        layers: List of layer definitions (alternative to layers_path)
        layers_path: Path to layers JSON file
        assets: Dict of asset definitions (alternative to assets_path)
        assets_path: Path to assets JSON file
        data_root: Root directory for atlas data — the session's workspace
        name: Atlas name
        admin_emails: List of admin email addresses
        bbox: Bounding box dict (alternative to feature_collection)
        feature_collection: GeoJSON FeatureCollection with extent and properties
        
    Returns:
        Complete atlas configuration dictionary
    """
    if admin_emails is None:
        admin_emails = []
    
    # Build the configuration
    config = create_config(
        config=config,
        layers=layers,
        layers_path=layers_path,
        assets=assets,
        assets_path=assets_path,
        data_root=data_root,
        name=name,
        admin_emails=admin_emails,
        bbox=bbox,
        feature_collection=feature_collection
    )
    
    # Now create directory structure.
    #
    # Nothing here makes a symlink any more (#159 task 7). `create` runs inside
    # a session, whose workspace already has `staging/local` pointed at the
    # managed shared cache by `atlas_shared.link_into_workspace` — pointing it
    # at `shared_dir` here would clobber that and send every shared-data read
    # back at the box's /root/data. `CURRENT` is gone with the version
    # directories. Neither could survive a write-back regardless: S3 has no
    # symlinks.
    p = Path(data_root) / config['name']
    p.mkdir(parents=True, exist_ok=True)

    (p / 'staging').mkdir(parents=True, exist_ok=True)
    (p / 'staging' / 'outlets').mkdir(parents=True, exist_ok=True)
    (p / 'staging' / 'layers').mkdir(parents=True, exist_ok=True)
    
    # Create directories and htpasswds for assets
    for asset_name, asset in config['assets'].items():
        if asset['type'] == 'inlet':
            (p / 'staging' / 'deltas' / asset['out_layer'] / 'work').mkdir(parents=True, exist_ok=True)
            if asset.get('access', ['public']).count('public') == 0:
                add_htpasswds(config, p / 'staging' / 'deltas' / asset['out_layer'], asset.get('access', []))
        elif asset['type'] == 'outlet':
            (p / 'staging' / 'outlets' / asset_name / 'work').mkdir(parents=True, exist_ok=True)
            if asset.get('access', ['public']).count('public') == 0:
                add_htpasswds(config, p / 'staging' / 'outlets' / asset_name, asset['access'])
    
    # Create directories and htpasswds for layers
    for layer_config in config['dataswale']['layers']:
        (p / 'staging' / 'layers' / layer_config['name']).mkdir(parents=True, exist_ok=True)
        if layer_config.get('access', ['public']).count('public') == 0:
            add_htpasswds(config, p / 'staging' / 'layers' / layer_config['name'], layer_config['access'])
    
    # No layer data is written here. `regions` used to be seeded with the
    # atlas's own bbox feature, which overwrote hand-drawn regions on every full
    # build (#188). It's an ordinary starter layer now: empty until a starter,
    # upload or edit fills it (refresh_all_vector_layers initializes it).

    # Write config file
    config_path = p / 'staging' / 'atlas_config.json'
    logger.info(f"Writing config to {config_path}")
    json.dump(config, open(config_path, 'w'), indent=2)
    
    return config

    # populate

    
def delete():
    pass

def new_version():
    pass

_BUILD_DEFAULT_ROLES = {"internal": "internal", "admin": "admin"}

REQUIRED_ATLAS_PROPERTIES = [
    'name', 'data_root', 'shared_dir',
    'admin_emails', 'base_url', 'port', 'versioned_outlets', 'logo_url',
]


def setup_role_htpasswds(data_root: str, atlas_name: str):
    """Create per-role htpasswd files used by nginx for auth.

    Reads passwords from {data_root}/roles/{atlas_name}_roles.json, falling
    back to infrastructure/htpasswd/roles/{atlas_name}_roles.json in the repo,
    then to built-in defaults.
    """
    data_root = Path(data_root)
    roles_dir = data_root / "roles" / atlas_name
    roles_dir.mkdir(parents=True, exist_ok=True)

    data_root_roles_json = data_root / "roles" / f"{atlas_name}_roles.json"
    repo_root = Path(__file__).parent.parent
    infra_roles_json = repo_root / "infrastructure" / "htpasswd" / "roles" / f"{atlas_name}_roles.json"

    if data_root_roles_json.exists():
        roles_json = data_root_roles_json
    elif infra_roles_json.exists():
        roles_json = infra_roles_json
        logger.warning(f"Using roles from repo: {infra_roles_json}")
    else:
        roles_json = None
        logger.warning(f"No roles file found for {atlas_name}, using defaults")

    roles = dict(_BUILD_DEFAULT_ROLES)
    if roles_json:
        with open(roles_json) as f:
            roles = json.load(f)

    if not data_root_roles_json.exists():
        data_root_roles_json.parent.mkdir(parents=True, exist_ok=True)
        with open(data_root_roles_json, 'w') as f:
            json.dump(roles, f, indent=2)

    admin_password = roles.get("admin")
    for role, password in roles.items():
        htpasswd_file = roles_dir / f"{role}.htpasswd"
        flag = "bc" if not htpasswd_file.exists() else "b"
        os.system(f"htpasswd -{flag} {htpasswd_file} {role} {password}")
        if role != "admin" and admin_password:
            os.system(f"htpasswd -b {htpasswd_file} admin {admin_password}")
        logger.info(f"Wrote {htpasswd_file}")


def build_atlas(
    name: str,
    data_root: str,
    shared_dir: str,
    admin_emails: List[str],
    base_url: str,
    app_url: str,
    port: int,
    versioned_outlets: List[str],
    logo_url: str,
    geometry: Dict[str, Any],
    assets_path: str = None,
    layers_path: str = None,
    assets: Dict[str, Any] = None,
    layers: List[Dict[str, Any]] = None,
    config_only: bool = False,
    extra_props: Dict[str, Any] = None,
):
    """Build a new atlas or regenerate config for an existing one.

    Returns (atlas_config dict, Path to written atlas_config.json).
    Equivalent to running: python scripts/build_atlas.py [config_only] <geojson>

    Accepts either file paths (assets_path/layers_path) or inline dicts
    (assets/layers). At least one pair must be provided.
    """
    from datetime import datetime as _dt

    if assets_path is not None and not Path(assets_path).exists():
        raise FileNotFoundError(f"Assets file not found: {assets_path}")
    if layers_path is not None and not Path(layers_path).exists():
        raise FileNotFoundError(f"Layers file not found: {layers_path}")
    if not Path(data_root).exists():
        raise FileNotFoundError(f"Data root not found: {data_root}")
    # `shared_dir` is no longer checked or used. Shared data is fetched on
    # demand into the session's managed cache (atlas_shared), so the property
    # names a directory that need not exist on the machine doing the build.

    feature_collection = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "geometry": geometry,
            "properties": {
                **(extra_props or {}),
                "name": name,
                "admin_emails": admin_emails or [],
                "base_url": base_url,
                "app_url": app_url,
                "atlasappport": port,
                "logo": logo_url,
                "versioned_outlets": versioned_outlets or [],
            },
        }],
    }

    config_path = Path(data_root) / name / 'staging' / 'atlas_config.json'
    setup_role_htpasswds(data_root, name)

    if config_only:
        # No atlas_config-BACKUP-{timestamp}.json. Under a session that backup
        # would be written back to S3, re-hydrated by every later session, and
        # accumulate without limit — and it is redundant besides: the private
        # bucket keeps the previous object version of the config already.
        config = create_config(
            layers_path=layers_path,
            layers=layers,
            assets_path=assets_path,
            assets=assets,
            data_root=data_root,
            feature_collection=feature_collection,
        )
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(config_path, 'w') as f:
            json.dump(config, f, indent=2)
    else:
        config = create(
            layers_path=layers_path,
            layers=layers,
            assets_path=assets_path,
            assets=assets,
            data_root=data_root,
            feature_collection=feature_collection,
        )
        materialize(config, 'notebook')
        if 'console' in config.get('assets', {}):
            materialize(config, 'console')

    return config, config_path


def build_atlas_from_geojson(geojson_path, config_only: bool = False,
                             data_root=None):
    """Build or regenerate an atlas from its GeoJSON config file.

    Equivalent to: python scripts/build_atlas.py [config_only] <geojson_path>

    Returns (atlas_config dict, Path to written atlas_config.json).

    `data_root` overrides the `data_root` property in the GeoJSON. A source
    file names the box's tree (`/root/swales_dev`), which is exactly where a
    build must NOT write once compute runs in a session workspace — so the
    caller passes `session.workspace_root` and the property becomes what it
    always really was: a default for running outside a session.

    Accepts two source formats:
    - Inline: 'assets' (dict) and 'layers' (dict keyed by name) embedded as
      GeoJSON feature properties. Single-file format — no external JSON files.
    - File-path: 'assets_path' and 'layers_path' strings pointing to separate
      JSON files. Legacy format, still fully supported.
    """
    geojson_path = Path(geojson_path)
    with open(geojson_path) as f:
        geojson_data = json.load(f)

    if geojson_data.get('type') != 'FeatureCollection':
        raise ValueError("GeoJSON must be a FeatureCollection")
    features = geojson_data.get('features', [])
    if not features:
        raise ValueError("GeoJSON must have at least one feature")

    feature = features[0]
    geometry = feature.get('geometry')
    if not geometry:
        raise ValueError("First feature must have a geometry")

    props = feature.get('properties', {})
    missing = [p for p in REQUIRED_ATLAS_PROPERTIES if p not in props]
    if missing:
        raise ValueError(f"Missing required properties: {', '.join(missing)}")

    has_inline = isinstance(props.get('assets'), dict) and isinstance(props.get('layers'), dict)
    has_paths = 'assets_path' in props and 'layers_path' in props
    if not has_inline and not has_paths:
        raise ValueError(
            "GeoJSON must have either inline 'assets' and 'layers' dicts "
            "or 'assets_path' and 'layers_path' strings"
        )

    known = set(REQUIRED_ATLAS_PROPERTIES) | {'app_url', 'config_only', 'assets_path', 'layers_path', 'assets', 'layers'}
    extra_props = {k: v for k, v in props.items() if k not in known}

    mode = "config only" if config_only else "full atlas"
    logger.info(f"Building {mode} for '{props['name']}' from {geojson_path.name}")

    common = dict(
        name=props['name'],
        data_root=str(data_root) if data_root is not None else props['data_root'],
        shared_dir=props['shared_dir'],
        admin_emails=props['admin_emails'],
        base_url=props['base_url'],
        app_url=props.get('app_url', props['base_url']),
        port=props['port'],
        versioned_outlets=props['versioned_outlets'],
        logo_url=props['logo_url'],
        geometry=geometry,
        config_only=config_only,
        extra_props=extra_props,
    )

    if has_inline:
        # layers dict is keyed by name; inject name into each layer for downstream compatibility
        layers_list = [{'name': k, **v} for k, v in props['layers'].items()]
        return build_atlas(**common, assets=props['assets'], layers=layers_list)
    else:
        return build_atlas(**common, assets_path=props['assets_path'], layers_path=props['layers_path'])


def rename_layer(config, old_name, new_name, dry_run=False):
    """Rename a layer across all dataswale files and source config files.

    Updates: layer data directory, deltas directory, {atlas}_layers.json,
    and all in_layer/in_layers/out_layer/layers/regions_layer references in
    {atlas}_assets.json and all shared_*.json config files.

    After running (non-dry-run):
      1. python scripts/build_atlas.py config_only
      2. Rematerialize 'webmap' and 'console'
      3. grep -r '<old_name>' configuration/  (sanity check on built config)

    Note: shared_*.json updates affect all atlases using those templates.
    """
    import dataswale_geojson

    name = config['name']
    staging_path = Path(config['data_root']) / name / 'staging'
    config_dir = shared_config_directory()

    layer_names = [l['name'] for l in config['dataswale']['layers']]
    if old_name not in layer_names:
        raise ValueError(f"Layer '{old_name}' not found. Available: {layer_names}")
    if new_name in layer_names:
        raise ValueError(f"Layer '{new_name}' already exists in config.")

    prefix = "[DRY RUN] " if dry_run else ""
    print(f"{prefix}Renaming layer '{old_name}' → '{new_name}' in atlas '{name}'\n")

    print("Filesystem:")
    dataswale_geojson.rename_layer_file(staging_path, old_name, new_name, dry_run=dry_run)
    dataswale_geojson.rename_deltas_dir(staging_path, old_name, new_name, dry_run=dry_run)

    print("\nConfig files:")
    layers_json = config_dir / f'{name}_layers.json'
    utils.rename_layer_key(layers_json, old_name, new_name, dry_run=dry_run)

    asset_configs = ([config_dir / f'{name}_assets.json']
                     + list(config_dir.glob('shared_*.json')))
    utils.replace_layer_references(asset_configs, old_name, new_name, dry_run=dry_run)

    if config.get('email_photo_default_layer') == old_name:
        print(f"\nWARNING: email_photo_default_layer='{old_name}' in {name}.geojson"
              f" — update manually to '{new_name}'.")

    if not dry_run:
        print(f"\nNext steps:")
        print(f"  1. python scripts/build_atlas.py config_only")
        print(f"  2. Rematerialize 'webmap' and 'console'")
        print(f"  3. grep -r '{old_name}' {config_dir}")


def plan_layer_copy(assets, old_name, new_name):
    """Decide how assets should change when copying layer old_name → new_name.

    Pure function (no filesystem, no registries): classifies each asset by its
    resolved layer-reference fields. Returns (clones, appends):

      clones:  list of dicts {"base_key", "new_key", "overrides"} — assets whose
               effective *output* is old_name. A copy named {base_key}_{new_name}
               is created with overrides applied (out_layer/in_layer → new_name).
      appends: list of asset keys whose in_layers list contains old_name and
               should have new_name appended (multi-layer outlets: webmap/webedit).

    `assets` is the resolved runtime assets dict (config['assets']); each value is
    read for its resolved 'config' fields, falling back to top-level fields.
    """
    clones = []
    appends = []
    for key, asset in assets.items():
        if not isinstance(asset, dict):
            continue
        resolved = asset.get('config', asset)
        out_layer = resolved.get('out_layer')
        in_layer = resolved.get('in_layer')
        in_layers = resolved.get('in_layers')

        # Producer: effective output is old_name.
        if out_layer == old_name:
            overrides = {'out_layer': new_name}
            if in_layer == old_name:  # in-place transform (e.g. tiff_to_cog)
                overrides['in_layer'] = new_name
            clones.append({'base_key': key, 'new_key': f'{key}_{new_name}',
                           'overrides': overrides})
        elif out_layer is None and in_layer == old_name:
            # in-place eddy or single-layer outlet (e.g. s3_upload) targeting old_name
            clones.append({'base_key': key, 'new_key': f'{key}_{new_name}',
                           'overrides': {'in_layer': new_name}})

        # Consumer: multi-layer outlet listing old_name.
        if isinstance(in_layers, list) and old_name in in_layers:
            appends.append(key)

    return clones, appends


def copy_layer(config, old_name, new_name, rebuild=True):
    """Copy a layer (data + layer definition + producing/consuming assets).

    Creates new_name as an independent copy of old_name:
      - copies the layer data directory (data only, no deltas)
      - deep-copies the layer definition in the source {atlas}.geojson
      - clones inlet/eddy/outlet assets whose output is old_name to
        {asset}_{new_name} targeting new_name (see plan_layer_copy)
      - appends new_name to in_layers of outlets that list old_name (webmap/webedit)
      - rebuilds atlas_config.json (config_only) so the change takes effect

    Single-file GeoJSON config format only. After running, rematerialize
    'webmap', 'webedit', and 'console' on the server for the new layer to appear.
    """
    import dataswale_geojson

    name = config['name']
    staging_path = Path(config['data_root']) / name / 'staging'
    config_dir = shared_config_directory()
    geojson_path = source_geojson_path(config)

    layer_names = [l['name'] for l in config['dataswale']['layers']]
    if old_name not in layer_names:
        raise ValueError(f"Layer '{old_name}' not found. Available: {layer_names}")
    if new_name in layer_names:
        raise ValueError(f"Layer '{new_name}' already exists in config.")

    print(f"Copying layer '{old_name}' → '{new_name}' in atlas '{name}'\n")

    print("Filesystem:")
    dataswale_geojson.copy_layer_file(staging_path, old_name, new_name)

    if not geojson_path.exists():
        raise FileNotFoundError(
            f"Source GeoJSON not found: {geojson_path}. copy_layer supports the "
            f"single-file GeoJSON config format only.")

    gj = json.load(open(geojson_path))
    props = gj['features'][0]['properties']
    if 'layers' not in props or 'assets' not in props:
        raise ValueError(
            f"{geojson_path.name} does not use the single-file (inline layers/assets) "
            f"format; copy_layer supports that format only.")

    layers = props['layers']
    assets = props['assets']

    print("\nConfig files:")
    # Layer definition (dict keyed by name).
    if old_name not in layers:
        raise ValueError(f"Layer '{old_name}' not found in {geojson_path.name} layers.")
    if new_name in layers:
        raise ValueError(f"Layer '{new_name}' already exists in {geojson_path.name} layers.")
    layers[new_name] = copy.deepcopy(layers[old_name])
    print(f"  layers: '{old_name}' → '{new_name}'")

    # Asset clones/appends, decided from the resolved runtime config.
    clones, appends = plan_layer_copy(config['assets'], old_name, new_name)
    for c in clones:
        base_key, new_key, overrides = c['base_key'], c['new_key'], c['overrides']
        if base_key not in assets:
            print(f"  WARNING: asset '{base_key}' not found in {geojson_path.name}, skipping clone")
            continue
        if new_key in assets:
            print(f"  WARNING: asset '{new_key}' already exists, skipping clone")
            continue
        new_asset = copy.deepcopy(assets[base_key])
        new_asset.update(overrides)
        assets[new_key] = new_asset
        print(f"  asset clone: '{base_key}' → '{new_key}' ({overrides})")
    for key in appends:
        in_layers = assets[key].get('in_layers')
        if isinstance(in_layers, list) and new_name not in in_layers:
            in_layers.append(new_name)
            print(f"  asset '{key}': appended '{new_name}' to in_layers")

    write_source_geojson(geojson_path, gj)

    if rebuild:
        print("\nRebuilding config (config_only):")
        build_atlas_from_geojson(geojson_path, config_only=True,
                                 data_root=config['data_root'])

    print(f"\nNext steps (on server):")
    print(f"  1. Rematerialize 'webmap', 'webedit', and 'console'")
    print(f"  2. grep -r '{new_name}' {config_dir}  (sanity check)")


# Default styling for a freshly imported layer: dark green, thick lines, big dots.
_ADD_LAYER_COLOR = [12, 94, 46]    # dark green
_ADD_LAYER_STROKE = [6, 60, 28]    # darker green outline/stroke


def _rgb_hex(rgb):
    return '#%02x%02x%02x' % (int(rgb[0]), int(rgb[1]), int(rgb[2]))


def _parse_color(color):
    """Normalize a color to an [r, g, b] list. Accepts a hex string
    ('#FFAA33' or 'FFAA33') or an [r, g, b] sequence. None passes through."""
    if color is None:
        return None
    if isinstance(color, str):
        h = color.strip().lstrip('#')
        if len(h) != 6:
            raise ValueError(f"Invalid hex color: {color!r} (expected '#RRGGBB')")
        return [int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)]
    return [int(color[0]), int(color[1]), int(color[2])]


def _default_layer_style(geometry_type, color=None, width=None):
    """Styling defaults for an imported layer: dark green, thick lines, big dots.

    Returns (color_rgb, extra_fields). extra_fields carries an explicit 'paint'
    override because the webmap generator otherwise leaves a plain import hard
    to see — point layers get no circle paint, and line-width is data-driven
    (`["get","vector_width"]`), which is absent on imported features.

    `width` is one number in pixels whose meaning depends on the geometry:
    line-width for lines, circle-radius for points. Polygons ignore it — a
    MapLibre fill outline is always 1px.
    """
    color = _parse_color(color) or list(_ADD_LAYER_COLOR)
    css = _rgb_hex(color)
    stroke = _rgb_hex(_ADD_LAYER_STROKE)
    if geometry_type == 'linestring':
        return color, {"paint": {"line-color": css,
                                 "line-width": width if width is not None else 4}}
    if geometry_type == 'polygon':
        return color, {"fill_color": color,
                       "paint": {"fill-color": css, "fill-opacity": 0.5,
                                 "fill-outline-color": stroke}}
    # point (default)
    return color, {"paint": {"circle-radius": width if width is not None else 9,
                             "circle-color": css,
                             "circle-stroke-width": 1.5, "circle-stroke-color": stroke}}


# Layer names become directory names (layers/{name}/), S3 keys and config keys,
# so they are restricted to a safe identifier: no '/', '..', spaces or capitals.
LAYER_NAME_PATTERN = re.compile(r'^[a-z][a-z0-9_]{0,48}$')
ADD_LAYER_GEOMETRIES = ('point', 'linestring', 'polygon')
ADD_LAYER_SOURCES = ('s3', 'empty')

# The paint key each geometry colours with, for a colour map.
_COLOR_PAINT_KEY = {'point': 'circle-color', 'linestring': 'line-color',
                    'polygon': 'fill-color'}


def validate_layer_name(layer_name):
    if not isinstance(layer_name, str) or not LAYER_NAME_PATTERN.match(layer_name):
        raise ValueError(
            f"Invalid layer name {layer_name!r}: use lowercase letters, digits and "
            f"underscores, starting with a letter (max 49 characters).")


# GeoJSON geometry types each Add Layer geometry accepts (Multi* included).
_GEOJSON_TYPES_FOR = {
    'point': {'Point', 'MultiPoint'},
    'linestring': {'LineString', 'MultiLineString'},
    'polygon': {'Polygon', 'MultiPolygon'},
}


def validate_layer_upload(fc, geometry_type):
    """Check an uploaded GeoJSON before anything is written anywhere. Pure.

    Must be a FeatureCollection whose features all have the chosen geometry
    (null geometries allowed — tabular rows). Raises ValueError naming what
    was found, so the form can tell the user what to change. Returns the
    feature count.
    """
    if not isinstance(fc, dict) or fc.get('type') != 'FeatureCollection' \
            or not isinstance(fc.get('features'), list):
        raise ValueError("Upload must be a GeoJSON FeatureCollection.")
    if not fc['features']:
        raise ValueError("Upload has no features.")
    if geometry_type not in _GEOJSON_TYPES_FOR:
        raise ValueError(f"Unsupported geometry {geometry_type!r}")
    found = {(f.get('geometry') or {}).get('type') for f in fc['features']
             if isinstance(f, dict)} - {None}
    wrong = found - _GEOJSON_TYPES_FOR[geometry_type]
    if wrong:
        raise ValueError(f"Layer type is {geometry_type} but the file contains "
                         f"{', '.join(sorted(wrong))} geometries.")
    return len(fc['features'])


def plan_add_layer(assets, layer_name, geometry_type='point', color=None,
                   s3_bucket='scs-internal', s3_key=None, consumers=None,
                   source='s3', label_property=None, width=None, colormap=None,
                   icon=None, opacity=None, label_field=None, polygon_shape=None, icons=(),
                   access=('public',)):
    """Decide the config additions for a new vector layer. Pure.

    access:         the layer's access tiers, always written explicitly (#175).
                    Public by default, which is what the box serves today.

    source:         's3'    — an s3_geojson inlet imports s3://{s3_bucket}/{s3_key}
                    'empty' — no inlet; the layer is filled by hand (webedit,
                              photo/email ingest), like culverts.
    label_property: s3 only: a feature property copied into `name` at import
                    (alterations.canonicalize). Rewrites the data, so it is the
                    CLI/GET option; the console form sends label_field instead.
    label_field:    the property the map labels from, as display config —
                    reversible, and it works for a hand-drawn layer too. Added
                    to editable_columns so webedit can set it.
    icon/opacity:   styling shared with the Edit Layer form (plan_edit_layer).
    width:          pixels; line-width for lines, circle-radius for points,
                    ignored for polygons.
    colormap:       {"palette", "property", "min", "max"} — colour by a numeric
                    property over a named palette (map_style.PALETTES) instead of
                    the single `color`. Emits the MapLibre ramp and a matching
                    qgis_color_stops so PDFs use the same colours.

    Returns a dict:
      layer_def:      the {atlas}.geojson layer definition
      inlet_key:      asset key for the inlet (== layer_name, a convention), or
                      None for an empty layer.
      inlet_asset:    the inlet asset dict (config_def 's3_geojson_inlet'), or
                      None. It MUST carry 'out_layer' == layer_name: delta_path
                      routes the delta to deltas/{out_layer}/ (and thence
                      layers/{out_layer}/ on refresh). The asset name only
                      prefixes the delta file.
      consumer_edits: list of (asset_key, field) to append layer_name to —
                      'in_layers' for webmap/webedit, 'layers' for sqldb.

    `assets` is the resolved runtime assets dict (config['assets']); used only
    to discover which named consumers exist and which list-field they use.
    """
    validate_layer_name(layer_name)
    if geometry_type not in ADD_LAYER_GEOMETRIES:
        raise ValueError(f"Unsupported geometry {geometry_type!r}; "
                         f"expected one of {ADD_LAYER_GEOMETRIES}")
    if source not in ADD_LAYER_SOURCES:
        raise ValueError(f"Unknown source {source!r}; expected one of {ADD_LAYER_SOURCES}")

    if consumers is None:
        consumers = ['webmap', 'webedit', 'sqldb']
    color_rgb, extra = _default_layer_style(geometry_type, color, width)
    layer_def = {"name": layer_name, "geometry_type": geometry_type,
                 "color": color_rgb, "interaction": "interface",
                 "add_labels": bool(label_property), "access": list(access)}
    layer_def.update(extra)

    if colormap:
        prop = colormap['property']
        palette, lo, hi = colormap['palette'], colormap['min'], colormap['max']
        layer_def['paint'][_COLOR_PAINT_KEY[geometry_type]] = \
            map_style.palette_paint_expression(prop, palette, lo, hi)
        layer_def['qgis_color_stops'] = map_style.palette_qgis_color_stops(prop, palette, lo, hi)
        # Without show_attributes + editable_columns there is no popup, and a
        # ramp you cannot click to read the value of is hard to interpret.
        layer_def['show_attributes'] = True
        layer_def['editable_columns'] = [{"name": prop, "type": "number"}]

    # Icon, opacity and label_field mean the same thing here as in a restyle,
    # so the Edit Layer planner owns them and this stays one implementation.
    restyle = {k: v for k, v in (('icon', icon), ('opacity', opacity),
                                 ('label_field', label_field),
                                 ('polygon_shape', polygon_shape)) if v is not None}
    if restyle:
        layer_def = plan_edit_layer(layer_def, restyle, icons=icons)

    inlet_key, inlet_asset = None, None
    if source == 'empty':
        # Hand-drawn features need somewhere to type the label.
        columns = layer_def.setdefault('editable_columns', [])
        columns.insert(0, {"name": "name", "type": "string", "default": ""})
    else:
        inlet_key = layer_name
        inlet_asset = {"type": "inlet", "name": layer_name,
                       "config_def": "s3_geojson_inlet",
                       "out_layer": layer_name,
                       "s3_bucket": s3_bucket,
                       "s3_key": s3_key or f"imports/{layer_name}.geojson"}
        if label_property and label_property != 'name':
            inlet_asset['alterations'] = {
                "canonicalize": [{"to": "name", "from": [label_property]}]}

    consumer_edits = []
    for key in consumers:
        asset = assets.get(key)
        if not isinstance(asset, dict):
            continue
        resolved = asset.get('config', asset)
        if 'in_layers' in resolved or 'in_layers' in asset:
            consumer_edits.append((key, 'in_layers'))
        elif 'layers' in resolved or 'layers' in asset:
            consumer_edits.append((key, 'layers'))

    return {"layer_name": layer_name, "layer_def": layer_def,
            "inlet_key": inlet_key, "inlet_asset": inlet_asset,
            "consumer_edits": consumer_edits}


def write_source_geojson(geojson_path, gj):
    """Write an atlas's source GeoJSON, refusing a change that breaks it.

    Every console layer action (add, edit, copy, delete) writes through here,
    and runs the same checks as `scripts/atlas_config.py push`
    (`config_checks`). Only problems the change *introduces* are refused, so an
    atlas with an older, unrelated problem can still be edited. Raises
    ValueError without writing.
    """
    import config_checks

    geojson_path = Path(geojson_path)
    shared = config_checks.load_shared(shared_config_directory())

    def problems(doc):
        try:
            return config_checks.atlas_config_problems(doc['features'][0]['properties'], shared)
        except (KeyError, IndexError, TypeError):
            return ["not a single-feature atlas GeoJSON"]

    before = []
    if geojson_path.exists():
        try:
            before = problems(json.load(open(geojson_path)))
        except ValueError:
            before = []
    introduced = [p for p in problems(gj) if p not in before]
    if introduced:
        raise ValueError("config change refused: " + "; ".join(introduced))
    indent = utils._detect_indent(geojson_path) if geojson_path.exists() else 4
    with open(geojson_path, 'w') as f:
        json.dump(gj, f, indent=indent)


def source_geojson_path(config):
    """The single-file GeoJSON an atlas is built from, or None.

    Two locations, in order:

    1. ``staging/atlas.geojson`` — inside the atlas, so it travels with it.
       `/create_atlas` has written this since the starter work, and it is the
       only form that works once compute runs in a session: it is hydrated with
       everything else and an edit to it is written back.
    2. ``configuration/{name}.geojson`` in the running code checkout — where
       the hand-maintained atlases still keep theirs. Editing a file in a git
       checkout from the server is the tension this is on its way out of; it
       stays until the seed carries every atlas's source into staging.
    """
    in_staging = (Path(config['data_root']) / config['name'] / 'staging'
                  / 'atlas.geojson')
    if in_staging.is_file():
        return in_staging

    in_repo = shared_config_directory() / f"{config['name']}.geojson"
    return in_repo if in_repo.is_file() else None


# Styling the console's Edit Layer form can change, per geometry. One "width"
# covers all three: a line's width, a dot's radius, and — when a point layer
# uses an icon — its icon size, scaled so the default dot radius maps to 1.0.
_DEFAULT_POINT_WIDTH = 9
EDIT_LAYER_FIELDS = ('color', 'fill_color', 'opacity', 'width', 'icon', 'add_labels',
                     'label_field', 'colormap', 'visible', 'polygon_shape')


def available_icons(config=None, app_dir=None):
    """Icon names (PNG stems) a point layer can use, from templates/icons.

    Sprites are built per layer from `symbol.png` (generate_sprite_from_layers),
    so any of these works on any point layer — but only when add_labels is on,
    because the icon rides on the label layer.
    """
    if app_dir is None:
        # The running code checkout, like shared_config_directory().
        app_dir = shared_config_directory().parent
    icons_dir = Path(app_dir) / 'templates' / 'icons'
    if not icons_dir.is_dir():
        return []
    return sorted(p.stem for p in icons_dir.glob('*.png'))


def plan_edit_layer(layer_def, changes, icons=()):
    """Apply Edit Layer form changes to one layer definition. Pure.

    changes may carry any of EDIT_LAYER_FIELDS; anything absent is left alone,
    so the form can send only what it touched. Returns a new layer def.

    Deliberately cannot rename a layer: the name is the identifier in the
    config, the delta paths, the outlets and the sprite, so renaming is
    rename_layer's job, not a styling form's.
    """
    unknown = set(changes) - set(EDIT_LAYER_FIELDS)
    if unknown:
        raise ValueError(f"Cannot change {sorted(unknown)} here; "
                         f"editable: {sorted(EDIT_LAYER_FIELDS)}")

    layer = copy.deepcopy(layer_def)
    geometry = layer.get('geometry_type', 'point')
    if geometry not in ADD_LAYER_GEOMETRIES:
        raise ValueError(f"Cannot style a {geometry} layer here.")
    paint = dict(layer.get('paint') or {})

    if 'color' in changes and changes['color'] is not None:
        # For a polygon this is the outline; its interior is fill_color.
        layer['color'] = _parse_color(changes['color'])

    if 'fill_color' in changes and changes['fill_color'] is not None:
        if geometry != 'polygon':
            raise ValueError("Only polygon layers have a separate fill colour.")
        layer['fill_color'] = _parse_color(changes['fill_color'])

    if 'opacity' in changes and changes['opacity'] is not None:
        opacity = float(changes['opacity'])
        if not 0 <= opacity <= 1:
            raise ValueError(f"Opacity must be between 0 and 1, got {opacity}")
        if geometry == 'polygon':
            layer['fill_opacity'] = opacity
        paint[{'point': 'circle-opacity', 'linestring': 'line-opacity',
               'polygon': 'fill-opacity'}[geometry]] = opacity

    if 'width' in changes and changes['width'] is not None:
        width = float(changes['width'])
        if width <= 0:
            raise ValueError(f"Width must be greater than 0, got {width}")
        width = int(width) if width == int(width) else width
        if geometry == 'linestring':
            paint['line-width'] = width
        elif geometry == 'point':
            paint['circle-radius'] = width
        # polygons: a MapLibre fill outline is always 1px, so width is ignored.

    if 'icon' in changes:
        icon = (changes['icon'] or '').strip()
        if icon:
            if geometry != 'point':
                raise ValueError("Only point layers can use an icon.")
            if icons and icon not in icons:
                raise ValueError(f"Unknown icon {icon!r}; available: {sorted(icons)}")
            layer['symbol'] = {'png': f'{icon}.png', 'icon': icon}
            # The icon replaces the dot, and rides on the label layer.
            layer['add_labels'] = True
        else:
            layer.pop('symbol', None)
            layer.pop('icon-size', None)

    # icon-size follows width whenever the layer ends up with an icon, so the
    # form keeps one control: the default dot radius (9) means icon-size 1.0.
    # The dot itself goes away — the icon is what the reader should see.
    if layer.get('symbol'):
        if 'width' in changes and changes['width'] is not None:
            layer['icon-size'] = round(float(changes['width']) / _DEFAULT_POINT_WIDTH, 2)
        paint['circle-radius'] = 0

    if 'add_labels' in changes:
        layer['add_labels'] = bool(changes['add_labels'])

    if 'label_field' in changes:
        field = (changes['label_field'] or '').strip()
        if field and field != 'name':
            layer['label_field'] = field
            # Labels are drawn from this property, so it has to be editable in
            # webedit or a hand-drawn feature can never be given a label.
            columns = layer.setdefault('editable_columns', [])
            if not any(c.get('name') == field for c in columns):
                columns.append({'name': field, 'type': 'string', 'default': ''})
        else:
            layer.pop('label_field', None)

    if 'polygon_shape' in changes and changes['polygon_shape'] is not None:
        shape_mode = changes['polygon_shape']
        if geometry != 'polygon':
            raise ValueError("polygon_shape applies to polygon layers only.")
        if shape_mode not in utils.POLYGON_SHAPES:
            raise ValueError(f"Unknown polygon_shape {shape_mode!r}; "
                             f"expected one of {utils.POLYGON_SHAPES}")
        # Shapes features as they arrive (import, upload, draw); already-stored
        # geometry is left alone.
        if shape_mode == 'raw':
            layer.pop('polygon_shape', None)
        else:
            layer['polygon_shape'] = shape_mode

    if 'visible' in changes:
        # Webmap only: the PDF outlets draw whatever is in their own in_layers,
        # with no notion of a default-off layer.
        vis = dict(layer.get('vis') or {})
        layout = dict(vis.get('layout') or {})
        layout['visibility'] = 'visible' if changes['visible'] else 'none'
        vis['layout'] = layout
        layer['vis'] = vis

    if 'colormap' in changes:
        colormap = changes['colormap']
        if colormap:
            stops = map_style.palette_paint_expression(
                colormap['property'], colormap['palette'], colormap['min'], colormap['max'])
            paint[_COLOR_PAINT_KEY[geometry]] = stops
            layer['qgis_color_stops'] = map_style.palette_qgis_color_stops(
                colormap['property'], colormap['palette'], colormap['min'], colormap['max'])
        else:
            # Back to a flat colour: drop the ramp from both outputs.
            layer.pop('qgis_color_stops', None)
            paint.pop(_COLOR_PAINT_KEY[geometry], None)

    # A flat colour only reaches the map through paint, so write it there too —
    # unless a colour map is in force, which owns that key.
    has_ramp = isinstance(paint.get(_COLOR_PAINT_KEY[geometry]), list)
    if 'color' in changes and changes['color'] is not None:
        if geometry == 'polygon':
            paint['fill-outline-color'] = _rgb_hex(layer['color'])
        elif not has_ramp:
            paint[_COLOR_PAINT_KEY[geometry]] = _rgb_hex(layer['color'])
    if 'fill_color' in changes and changes['fill_color'] is not None and not has_ramp:
        paint['fill-color'] = _rgb_hex(layer['fill_color'])

    if paint:
        layer['paint'] = paint
    return layer


def styling_outlets(config, layer_name):
    """Outlet asset names that should be re-materialized after a styling change:
    the webmaps showing this layer.

    Deliberately not the PDF/QGIS outlets — they honour the same styling, but
    they are slow, so they are left for an explicit rebuild.
    """
    names = []
    for asset_name, asset in config.get('assets', {}).items():
        resolved = asset.get('config', asset)
        if resolved.get('fetch_type') not in ('webmap', 'webmap_private', 'webedit'):
            continue
        if layer_name in (resolved.get('in_layers') or asset.get('in_layers') or []):
            names.append(asset_name)
    return names


def edit_layer(config, layer_name, changes, rebuild=True, run_materialize=True):
    """Change one layer's styling in an existing atlas.

    Edits the layer definition in the atlas's source GeoJSON, rebuilds the
    config, and re-materializes the webmaps that show the layer. PDF and other
    slow outlets are left alone — `styling_outlets` says why.

    Returns (geojson_path, [outlet names materialized]).
    """
    name = config['name']
    data_root = config['data_root']
    staging_path = Path(data_root) / name / 'staging'
    geojson_path = source_geojson_path(config)
    if geojson_path is None:
        raise FileNotFoundError(
            f"No source GeoJSON for '{name}' in staging/atlas.geojson or "
            f"configuration/{name}.geojson. edit_layer supports the single-file "
            f"GeoJSON config format only.")

    gj = json.load(open(geojson_path))
    props = gj['features'][0]['properties']
    if 'layers' not in props:
        raise ValueError(f"{geojson_path.name} does not use the single-file format.")
    layers = props['layers']
    if layer_name not in layers:
        raise ValueError(f"No layer '{layer_name}' in {geojson_path.name}")

    # Plan from the RESOLVED layer, not the source entry: a layer written as
    # {"layer_def": "regions", ...} carries none of the template's values —
    # including geometry_type — so styling it from the source alone would treat
    # a polygon as a point. The resolved config is what the map actually draws.
    source = dict(layers[layer_name])
    resolved = next((l for l in config.get('dataswale', {}).get('layers', [])
                     if l.get('name') == layer_name), None)
    current = dict(resolved or {})
    current.update({k: v for k, v in source.items() if k != 'layer_def'})
    current.setdefault('name', layer_name)

    updated = plan_edit_layer(current, changes, icons=available_icons(config))

    # Overrides replace a key wholesale rather than merging into the template,
    # so the resolved values are written back as overrides — otherwise editing
    # one paint property would drop the rest of the template's paint block.
    new_def = {k: v for k, v in updated.items() if k != 'layer_def'}
    if 'layer_def' in source:
        new_def['layer_def'] = source['layer_def']
    layers[layer_name] = new_def
    print(f"Styling '{layer_name}': {sorted(changes)}")

    write_source_geojson(geojson_path, gj)

    materialized = []
    if rebuild:
        print("Rebuilding config (config_only)...")
        build_atlas_from_geojson(geojson_path, config_only=True,
                                 data_root=config['data_root'])
    if run_materialize:
        fresh = json.load(open(staging_path / 'atlas_config.json'))
        for outlet in styling_outlets(fresh, layer_name):
            print(f"  materializing {outlet}")
            materialize(fresh, outlet)
            materialized.append(outlet)
    return geojson_path, materialized


def set_federation(config, layer_name, action, entry, rebuild=True):
    """Add or remove one federated source on a layer (#224).

    Edits the layer's ``federate`` list in the source GeoJSON and rebuilds the
    config, nothing else: no resolver reads the list yet. ``entry`` is
    ``{atlas, layer, alterations?}``; see ``federation_sources.plan_federate_change``.

    Returns the layer's new ``federate`` list.
    """
    import federation_sources

    geojson_path = source_geojson_path(config)
    if geojson_path is None:
        raise FileNotFoundError(f"No source GeoJSON for '{config['name']}'.")
    gj = json.load(open(geojson_path))
    layers = gj['features'][0]['properties'].get('layers')
    if not isinstance(layers, dict) or layer_name not in layers:
        raise ValueError(f"No layer '{layer_name}' in {geojson_path.name}")

    layer_entry = dict(layers[layer_name])
    federate, changed = federation_sources.plan_federate_change(
        layer_entry.get('federate'), action, entry, own_atlas=config['name'])
    if not changed:
        return federate
    if federate:
        layer_entry['federate'] = federate
    else:
        layer_entry.pop('federate', None)
    layers[layer_name] = layer_entry
    write_source_geojson(geojson_path, gj)
    if rebuild:
        build_atlas_from_geojson(geojson_path, config_only=True,
                                 data_root=config['data_root'])
    return federate


def delete_layer_outlets(config, layer_name):
    """Outlets to re-materialize after deleting a layer: the webmaps that showed
    it, and the console/html pages, which list every layer in the config."""
    names = styling_outlets(config, layer_name)
    for asset_name, asset in config.get('assets', {}).items():
        if asset.get('config', asset).get('fetch_type') in ('console', 'html'):
            names.append(asset_name)
    return names


def delete_layer(config, layer_name, dry_run=False, run_materialize=True):
    """Delete a layer and every trace of it from an atlas's configuration.

    Removes the layer definition, the inlet/eddy assets that produce it, and its
    name from every other asset's layer lists (webmap in_layers, hidden_layers,
    sqldb layers...), per layer_plans.plan_layer_delete. Refuses — changing
    nothing — while anything else depends on it: an eddy reading it to build
    another layer, a runbook using it as regions_layer, the email default layer.

    The data is archived, not deleted: staging/layers/{name} and
    staging/deltas/{name} move to staging/deleted_layers/{name}__{timestamp}/.
    It has to be inside staging, since a session writes back only staging. It
    is archive (atlas_workspace.is_archive_path), so later sessions never
    download it, and publish copies only the layers the config names.

    Like the other console edits this writes the box's working-tree
    {atlas}.geojson and does not commit it (#195).

    Returns the plan, plus 'archived' and 'materialized' when not a dry run.
    """
    name = config['name']
    data_root = config['data_root']
    staging_path = Path(data_root) / name / 'staging'
    geojson_path = source_geojson_path(config)
    if geojson_path is None:
        raise FileNotFoundError(
            f"No source GeoJSON for '{name}' in staging/atlas.geojson or "
            f"configuration/{name}.geojson. delete_layer supports the single-file "
            f"GeoJSON config format only.")

    gj = json.load(open(geojson_path))
    props = gj['features'][0]['properties']
    if 'layers' not in props or 'assets' not in props:
        raise ValueError(f"{geojson_path.name} does not use the single-file format.")

    plan = layer_plans.plan_layer_delete(props, config['assets'], layer_name)
    if dry_run:
        return plan
    if plan['blockers']:
        raise ValueError(f"Cannot delete '{layer_name}': " + ' '.join(plan['blockers']))

    to_materialize = delete_layer_outlets(config, layer_name)

    # Config first: if writing it fails, no data has moved. Data left behind
    # after a config change is harmless; config pointing at archived data is not.
    layer_plans.apply_layer_delete(props, config['assets'], plan)
    write_source_geojson(geojson_path, gj)
    print(f"Deleted '{layer_name}' from {geojson_path.name}: assets {plan['remove_assets']}, "
          f"lists {plan['list_edits']}")

    archive = (staging_path / 'deleted_layers'
               / f"{layer_name}__{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    for kind in ('layers', 'deltas'):
        src = staging_path / kind / layer_name
        if src.exists():
            archive.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(archive / kind))
            print(f"  archived {src} -> {archive / kind}")
    plan['archived'] = str(archive) if archive.exists() else None

    print("Rebuilding config (config_only)...")
    build_atlas_from_geojson(geojson_path, config_only=True,
                             data_root=config['data_root'])

    plan['materialized'] = []
    if run_materialize:
        fresh = json.load(open(staging_path / 'atlas_config.json'))
        for outlet in to_materialize:
            if outlet in fresh.get('assets', {}):
                print(f"  materializing {outlet}")
                materialize(fresh, outlet)
                plan['materialized'].append(outlet)
    return plan


def add_layer(config, layer_name, s3_key=None, s3_bucket='scs-internal',
              geometry_type='point', color=None, consumers=None,
              rebuild=True, run_materialize=True,
              source='s3', label_property=None, width=None, colormap=None,
              icon=None, opacity=None, label_field=None, polygon_shape=None,
              access=('public',)):
    """Add a new vector layer to an existing atlas.

    source='s3' (default): assumes the GeoJSON file is ALREADY in S3 at
    s3://{s3_bucket}/{s3_key} (default key '{atlas}/imports/{layer_name}.geojson').
    Registers the layer plus a same-named s3_geojson inlet. The inlet
    bbox-filters to the atlas extent, so features outside the atlas are dropped.

    source='empty': registers the layer only, and writes an empty layer file so
    consumers don't 404 on it (#135) before anything has been drawn.

    Either way: wires the layer into consumer outlets (webmap/webedit/sqldb by
    default), rebuilds config, and materializes. See plan_add_layer for
    label_property, width and colormap. Single-file GeoJSON config format only.
    """
    import dataswale_geojson

    name = config['name']
    data_root = config['data_root']
    staging_path = Path(data_root) / name / 'staging'
    geojson_path = source_geojson_path(config)

    if geojson_path is None:
        raise FileNotFoundError(
            f"No source GeoJSON for '{name}' in staging/atlas.geojson or "
            f"configuration/{name}.geojson. add_layer supports the single-file "
            f"GeoJSON config format only.")

    s3_key = s3_key or f"{name}/imports/{layer_name}.geojson"
    plan = plan_add_layer(config['assets'], layer_name, geometry_type=geometry_type,
                          color=color, s3_bucket=s3_bucket, s3_key=s3_key,
                          consumers=consumers, source=source,
                          label_property=label_property, width=width,
                          colormap=colormap, icon=icon, opacity=opacity,
                          label_field=label_field, polygon_shape=polygon_shape,
                          icons=available_icons(config), access=access)
    inlet_key = plan['inlet_key']

    gj = json.load(open(geojson_path))
    props = gj['features'][0]['properties']
    if 'layers' not in props or 'assets' not in props:
        raise ValueError(
            f"{geojson_path.name} does not use the single-file (inline layers/assets) format.")
    layers = props['layers']
    assets = props['assets']

    # Idempotent upsert: re-running repairs a partial S3 import (e.g. a prior
    # run that edited config but failed at materialize). Only layers we manage
    # — those whose inlet is an s3_geojson_inlet — may be overwritten; anything
    # else with this name, including any existing layer when adding an empty
    # one, is a genuine collision.
    managed = (inlet_key is not None
               and isinstance(assets.get(inlet_key), dict)
               and assets[inlet_key].get('config_def') == 's3_geojson_inlet')
    if (layer_name in layers or layer_name in assets) and not managed:
        raise ValueError(
            f"'{layer_name}' already exists in {geojson_path.name} and is not an "
            f"add_layer import; refusing to overwrite.")

    if managed:
        print(f"Repairing existing import '{layer_name}' in atlas '{name}'")
    else:
        print(f"Adding {source} layer '{layer_name}' ({geometry_type}) to atlas '{name}'")

    # Only add the layer def if missing, so re-runs don't clobber styling
    # customizations. Always (re)write an inlet so a repair fixes bucket/key.
    layers.setdefault(layer_name, plan['layer_def'])
    # A repaired partial import keeps its old def, which may predate declared
    # access (#175); give it the requested tier rather than refuse the repair.
    layers[layer_name].setdefault('access', list(access))
    print(f"  layers:  {layer_name}")
    if inlet_key:
        assets[inlet_key] = plan['inlet_asset']
        print(f"  assets:  inlet '{inlet_key}'  (s3://{s3_bucket}/{s3_key} -> layer '{layer_name}')")

    for key, field in plan['consumer_edits']:
        src = assets.get(key)
        if src is None:
            print(f"  WARNING: consumer '{key}' not in source geojson, skipping")
            continue
        current = src.get(field)
        if current is None:
            # Field lives only in the shared template; materialize the resolved
            # list into the source so we don't drop the template's entries.
            resolved = config['assets'].get(key, {})
            current = list(resolved.get('config', resolved).get(field, []))
        if layer_name not in current:
            current.append(layer_name)
            src[field] = current
            print(f"  asset '{key}': appended '{layer_name}' to {field}")

    write_source_geojson(geojson_path, gj)

    if rebuild:
        print("Rebuilding config (config_only)...")
        build_atlas_from_geojson(geojson_path, config_only=True,
                                 data_root=config['data_root'])

    if run_materialize:
        fresh = json.load(open(staging_path / 'atlas_config.json'))
        print("Materializing layer -> consumers...")
        if inlet_key:
            materialize(fresh, inlet_key)                            # inlet: S3 -> delta
            dataswale_geojson.refresh_vector_layer(fresh, layer_name)  # delta -> layer
        else:
            dataswale_geojson.clear_vector_layer(fresh, layer_name)   # empty layer file
        for key, _field in plan['consumer_edits']:
            materialize(fresh, key)
        for outlet in ('html', 'console'):
            if outlet in fresh.get('assets', {}):
                materialize(fresh, outlet)

    print(f"\nDone. Verify at /{name}/staging/outlets/webmap/")
    return geojson_path


def materialize(config: Dict[str, Any], asset_name: str, materializers: Dict[str, Any]=DEFAULT_MATERIALIZERS):
    materializer_name = config['assets'][asset_name]['config']['fetch_type']
    return materializers[materializer_name](config, asset_name)

