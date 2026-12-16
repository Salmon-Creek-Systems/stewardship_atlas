"""Object-store access for atlas outlets — the first slice of the storage seam.

Phase 2 of `documents/cloud_native_plan.md`: get the *read path* off the box.
Publishing a version pushes its **public** outlet directories to S3, where
CloudFront serves them statically. Nothing else moves yet — staging stays on
the box, protected outlets stay behind nginx, and the local `CURRENT ->`
symlink is left exactly as it is so the running server is unaffected.

Shape of this module (deliberate, see the Phase 2/3 discussion):

  * The **pure** half — access-tier logic, key construction, content types,
    walking a directory into an upload plan — has no boto3 import and no
    network. It is unit-testable in the bare local env.
  * The **S3** half imports boto3 lazily inside functions, matching the
    existing convention in `outlets.py` / `vector_inlets.py`.

That split is the seam. A different backend (local mirror, GCS, a real
database) reimplements the second half against the same plan objects; callers
in `versioning.py` only ever see `publish_public_outlets()`.

Not a general filesystem abstraction — Phase 3 generalizes this once there is
real usage to point at. Resist growing it before then.
"""

from pathlib import Path
import datetime
import json
import logging
import mimetypes
import os

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pure: configuration and access tiers
# ---------------------------------------------------------------------------

# Content types that matter for serving over CloudFront. mimetypes gets the
# common web ones right but not the geo formats, and a wrong type here is a
# browser-visible bug (a .pmtiles served as text/html will not range-request).
CONTENT_TYPES = {
    '.geojson': 'application/geo+json',
    '.json':    'application/json',
    '.html':    'text/html',
    '.js':      'application/javascript',
    '.css':     'text/css',
    '.pmtiles': 'application/octet-stream',
    '.db':      'application/octet-stream',
    '.gpkg':    'application/geopackage+sqlite3',
    '.parquet': 'application/vnd.apache.parquet',
    '.pdf':     'application/pdf',
    '.tif':     'image/tiff',
    '.tiff':    'image/tiff',
    '.png':     'image/png',
    '.jpg':     'image/jpeg',
    '.jpeg':    'image/jpeg',
    '.webp':    'image/webp',
    '.svg':     'image/svg+xml',
    '.txt':     'text/plain',
    '.md':      'text/markdown',
    '.csv':     'text/csv',
}

DEFAULT_CONTENT_TYPE = 'application/octet-stream'


def content_type_for(name) -> str:
    """Content type for a filename, geo formats included."""
    suffix = Path(name).suffix.lower()
    if suffix in CONTENT_TYPES:
        return CONTENT_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(str(name))
    return guessed or DEFAULT_CONTENT_TYPE


def normalize_access(access) -> list:
    """Coerce an ``access`` field to a list of tier names.

    The configs are inconsistent: mostly ``["admin"]`` but at least one bare
    string (``shared_outlets_config.json`` -> ``sqlquery``). Missing means
    public, matching the existing default in ``atlas.py``.
    """
    if access is None:
        return ['public']
    if isinstance(access, str):
        return [access]
    return list(access)


# Role-variant subdirectories inside a single outlet directory.
#
# `html` and `console` each generate ALL FOUR role variants in one pass —
# public/, internal/, admin/, technical/ — into one outlet directory (see the
# asset-method table in CLAUDE.md). So the outlet's own `access` field is the
# wrong granularity for them: the outlet reads as public because its *public*
# variant is, while the same directory also holds the admin console, whose HTML
# spells out the mutating API surface.
#
# Pruned at the first path segment only, which is where the variants live
# (html/admin/index.html). Deeper matches are left alone so a layer that happens
# to be named "admin" keeps its html/{layer}/attribution.html page.
PROTECTED_OUTLET_SUBDIRS = ('admin', 'internal', 'technical')


def is_protected_path(relative_posix: str) -> bool:
    """True when a path inside an outlet directory is a non-public role variant."""
    head, _, rest = relative_posix.partition('/')
    return bool(rest) and head in PROTECTED_OUTLET_SUBDIRS


def is_public(access) -> bool:
    """True when an asset is served to everyone.

    Fail-closed in spirit: only an explicit (or defaulted) ``public`` tier
    qualifies. Anything naming admin/internal/technical stays on the box.
    """
    return 'public' in normalize_access(access)


def asset_access(asset: dict):
    """An asset's declared access tiers, or None when it declares none.

    Read from the asset itself first, then from its shared template: a
    ``config_def`` is merged under ``asset['config']`` (#53), so ``access``
    set in ``shared_outlets_config.json`` lives there and was invisible to
    every check that read only the top level.
    """
    if asset.get('access') is not None:
        return asset['access']
    return (asset.get('config') or {}).get('access')


def outlets_missing_access(config: dict) -> list:
    """Allowlisted outlets that declare no access tier anywhere (#175).

    Such an outlet used to pass the public check by the fail-open default.
    It is now refused, and publish checks this list before writing anything.
    """
    assets = config.get('assets') or {}
    allowlist = (config.get('cloud') or {}).get('outlets') or []
    return sorted(name for name in allowlist
                  if (assets.get(name) or {}).get('type') == 'outlet'
                  and asset_access(assets[name]) is None)


# Bucket and distribution names describe the deployed substrate, not any one
# atlas, so they default in code and are overridden by environment. That is
# what lets `-c env_name=staging` run the entire system against a parallel set
# of buckets without editing a single atlas config — the rehearsal substrate
# is an env var, not eleven config edits.
DEFAULT_OUTLETS_BUCKET = 'scs-atlas-outlets-prod'
DEFAULT_PRIVATE_BUCKET = 'scs-atlas-private-prod'
DEFAULT_DISTRIBUTION_ID = 'E1A5S5MB0K3FZG'
DEFAULT_PUBLIC_BASE_URL = 'https://next.fireatlas.org'


def cloud_settings(config: dict) -> dict:
    """Resolve the cloud storage settings in force for this atlas.

    Resolution order is per-atlas config, then environment, then the code
    default. There is no longer an `enabled` flag: S3 is the source of truth,
    so every publish writes there and an atlas cannot opt out of its own
    storage backend.

    What *is* still per-atlas is `cloud.outlets` — the explicit allowlist of
    outlet directories that may be served publicly. That is the surviving
    guardrail, and it is deliberately the fail-closed one: `access` defaults to
    public in `atlas.py`, so an atlas with no allowlist would otherwise publish
    whatever happens to read as public, `sqldb` and its every-layer `atlas.db`
    included. Replacing a boolean gate with an explicit allowlist means one
    mechanism instead of two, and the one that survives is the one that fails
    safe.
    """
    cloud = config.get('cloud') or {}
    bucket = (cloud.get('outlets_bucket')
              or os.environ.get('ATLAS_OUTLETS_BUCKET')
              or DEFAULT_OUTLETS_BUCKET)
    return {
        'bucket': bucket,
        'outlets_bucket': bucket,
        'private_bucket': (cloud.get('private_bucket')
                           or os.environ.get('ATLAS_PRIVATE_BUCKET')
                           or DEFAULT_PRIVATE_BUCKET),
        'distribution_id': (cloud.get('distribution_id')
                            or os.environ.get('ATLAS_DISTRIBUTION_ID')
                            or DEFAULT_DISTRIBUTION_ID),
        'public_base_url': (cloud.get('public_base_url')
                            or os.environ.get('ATLAS_PUBLIC_BASE_URL')
                            or DEFAULT_PUBLIC_BASE_URL).rstrip('/'),
        'invalidate': cloud.get('invalidate', True),
        'outlets': cloud.get('outlets'),
    }


def publishable_outlets(config: dict) -> list:
    """Names of outlet assets whose built directory should go to S3.

    Filters, all reading existing config rather than anything new:

    1. ``type == 'outlet'`` — inlets and eddies produce layers, not served dirs.
    2. Public tier — the Phase 2 scope decision. Protected outlets keep being
       served from the box until the API moves in Phase 4.
    3. ``cloud.outlets`` — a **required** explicit allowlist. An atlas without
       one publishes no outlets at all.
    4. ``dataswale.versioned_outlets`` when set — already the publish snapshot
       filter (issue #131, C9). An outlet excluded from the snapshot has no
       directory in the version to upload.

    **Why the allowlist is required.** ``access`` is optional and absent means
    public (``atlas.py`` does ``.get('access', ['public'])``). That default
    predates anything actually being world-readable and it sweeps in outlets
    that should not be: ``sqldb`` builds an ``atlas.db`` containing *every*
    layer, admin-only ones included. While `cloud.enabled` existed, an
    un-migrated atlas was protected by being switched off; now that S3 is
    unconditional, the allowlist is the only thing standing between a
    fail-open default and a public bucket. So it is mandatory rather than
    advisory — this is the same failure that put 17 protected layers on
    CloudFront (#177), and it is not being left to a default a second time.

    Returns names sorted for stable, diffable logs.
    """
    assets = config.get('assets') or {}
    versioned = set((config.get('dataswale') or {}).get('versioned_outlets') or [])
    allowlist = (config.get('cloud') or {}).get('outlets')

    if allowlist is None:
        logger.warning(
            f"atlas_store: atlas '{config.get('name')}' has no `cloud.outlets` "
            f"allowlist — publishing no outlets. Add the list of outlet names "
            f"that may be served publicly to its config.")
        return []

    names = []
    for name, asset in assets.items():
        if asset.get('type') != 'outlet':
            continue
        if name not in allowlist:
            continue
        access = asset_access(asset)
        if access is None:
            # Fail closed (#175): no declared tier is not a public tier.
            logger.error(
                f"atlas_store: outlet '{name}' is allowlisted but declares no "
                f"access, so it is not published. Set `access` on the asset or "
                f"its shared template (#175).")
            continue
        # Checked even when an allowlist names it — a typo must never be able
        # to push an admin outlet into a public bucket.
        if not is_public(access):
            continue
        if versioned and name not in versioned:
            continue
        names.append(name)
    return sorted(names)


# ---------------------------------------------------------------------------
# Pure: keys and upload plans
# ---------------------------------------------------------------------------

def atlas_prefix(atlas_name: str) -> str:
    """Root key prefix for an atlas in the outlets bucket."""
    return atlas_name.strip('/')


def current_prefix(atlas_name: str) -> str:
    """Key prefix serving the currently published version.

    A copy, not a pointer: the live version's contents are written here, and
    since task 7 (2026-11) every version is *also* served at its own
    ``version_prefix``. A CloudFront KeyValueStore lookup that rewrites
    ``current/`` to the live version would drop this copy; deferred because
    publish, rollback and the verify scripts are proven against the copy.
    """
    return f"{atlas_prefix(atlas_name)}/current"


# First path segments under {atlas}/ in the outlets bucket that aren't
# versions. A version named like one of them would land on top of it.
RESERVED_ATLAS_SEGMENTS = frozenset({
    'current', 'current.json', 'staging', 'layers', 'catalog', 'jobs', 'tmp',
    'media', 'outlets', 'CURRENT'})


# First path segments of the site that are not atlases, so no atlas may take
# the name. Mirrors RESERVED in infrastructure/cdk/functions/viewer_request.js.
RESERVED_SITE_SEGMENTS = frozenset({
    'local', 'api', 'usage', 'superadmin', 'templates', 'create', 'create_atlas',
    'identify_as_scs', 'biochar_atlas_poc', 'shared', 'catalog'})


def version_prefix(atlas_name: str, version: str) -> str:
    """Key prefix serving one published version: ``{atlas}/{version}``.

    The same shape as the box's version directories, so a link to
    ``/{atlas}/{version}/outlets/webmap/`` works on both. Written once at
    publish and never pruned or overwritten: a version is immutable.
    """
    if (not version or '/' in version or version.startswith('.')
            or version in RESERVED_ATLAS_SEGMENTS):
        raise ValueError(f"'{version}' can't be a version name: it would collide "
                         f"with {atlas_prefix(atlas_name)}/{version}/")
    return f"{atlas_prefix(atlas_name)}/{version}"


def pointer_key(atlas_name: str) -> str:
    """Key of the small JSON object describing what is published.

    Deliberately *outside* ``current_prefix`` so pruning stale keys under the
    current prefix can never delete it.
    """
    return f"{atlas_prefix(atlas_name)}/current.json"


def catalog_prefix(atlas_name: str) -> str:
    """Where an atlas's STAC documents live — one stable place, not per version.

    Phase 2 wrote the whole ``stac/`` tree under ``catalog/{version}/``, which
    made every href version-scoped and left no fixed URL at which to ask "what
    versions are there". Documents are kilobytes, so the copy was never the
    expensive part; the addressability was. With one prefix, an Item written
    once keeps its URL forever and later version Catalogs link to it.
    """
    return f"{atlas_prefix(atlas_name)}/catalog"


def catalog_base_url(config: dict) -> str:
    """Absolute URL of the catalog directory, with trailing slash."""
    settings = cloud_settings(config)
    return f"{settings['public_base_url']}/{catalog_prefix(config['name'])}/"


def catalog_bucket(config: dict) -> str:
    """The catalog goes with the outlets it describes, so a reader that can
    reach a published webmap can reach its provenance."""
    return cloud_settings(config).get('outlets_bucket') or ''


def key_from_href(href: str, base_url: str, default_prefix: str = '') -> str:
    """Map a catalog href back to the S3 key holding it, or '' if it is foreign.

    Handles both shapes the documents carry: absolute hrefs built from
    ``catalog_base_url`` (Items, Collections, version Catalogs) and the
    ``./{name}/collection.json`` relatives the root Catalog uses for its
    children.
    """
    if not href:
        return ''
    prefix = base_url.rstrip('/') + '/'
    if href.startswith(prefix):
        relative = href[len(prefix):]
    elif href.startswith(('http://', 'https://', 's3://')):
        return ''
    else:
        relative = href[2:] if href.startswith('./') else href
    # Both shapes are relative to the catalog directory — `base_url` addresses
    # that same directory over HTTPS — so the key is the prefix plus the rest.
    if not relative or relative.startswith('/') or '..' in relative.split('/'):
        return ''
    return f"{default_prefix.rstrip('/')}/{relative}" if default_prefix else relative


def plan_upload(local_dir, key_prefix: str) -> list:
    """Walk a directory into a list of ``(Path, key, content_type)`` tuples.

    Symlinks are followed (``is_file()`` resolves them) because version
    snapshots are copied with ``symlinks=True`` and the *content* is what
    should be served. Empty directories are skipped — S3 has no such thing.

    Non-public role-variant subdirectories are pruned — see
    ``PROTECTED_OUTLET_SUBDIRS`` for why one outlet directory can hold more than
    one access tier.
    """
    local_dir = Path(local_dir)
    if not local_dir.is_dir():
        return []

    plan = []
    pruned = set()
    for path in sorted(local_dir.rglob('*')):
        if not path.is_file():
            continue
        relative = path.relative_to(local_dir).as_posix()
        if is_protected_path(relative):
            pruned.add(relative.partition('/')[0])
            continue
        plan.append((path, f"{key_prefix.rstrip('/')}/{relative}", content_type_for(path)))
    if pruned:
        logger.info(f"atlas_store: pruned role-variant subdirs from {local_dir}: "
                    f"{sorted(pruned)}")
    return plan


def plan_publish(config: dict, version_path, outlet_names=None) -> list:
    """Plan for every publishable outlet's files under ``{atlas}/current/outlets/``.

    ``version_path`` is the staging tree (a directory, or a
    ``staging_tree.CatalogTree``). Outlets with nothing built are skipped with a
    warning rather than failing the publish. Non-public role-variant
    subdirectories are pruned — see ``PROTECTED_OUTLET_SUBDIRS``.
    """
    import staging_tree
    tree = staging_tree.as_tree(version_path)
    atlas_name = config['name']
    names = publishable_outlets(config) if outlet_names is None else outlet_names

    plan = []
    for name in names:
        base = f'outlets/{name}/'
        rels = tree.rels(base)
        if not rels:
            logger.warning(f"atlas_store: no built files for public outlet '{name}' "
                           f"under {base} — skipping")
            continue
        pruned = set()
        for rel in rels:
            relative = rel[len(base):]
            if is_protected_path(relative):
                pruned.add(relative.partition('/')[0])
                continue
            plan.append((tree.source(rel),
                         f"{current_prefix(atlas_name)}/outlets/{name}/{relative}",
                         content_type_for(relative)))
        if pruned:
            logger.info(f"atlas_store: pruned role-variant subdirs from {name}: "
                        f"{sorted(pruned)}")
    return plan


# Outlets whose built pages request layer files over HTTP at view time, and so
# need their data mirrored beside them. Everything else (QGIS PDFs, GeoPackage
# and spreadsheet exports, the SQL database) consumes layers while building and
# ships a self-contained artifact.
CLIENT_FETCHED_OUTLETS = frozenset({'webmap', 'webedit', '3dview'})


def outlet_layer_names(config: dict, outlet_names=None) -> list:
    """Union of `in_layers` across the outlets that are actually published.

    This is the set of layers a public reader can reach, and it is derived from
    the same allowlist that decides which outlet directories ship — so a layer
    becomes publicly readable only because a published outlet references it,
    never because it happens to sit in the layer tree.
    """
    assets = config.get('assets') or {}
    names = publishable_outlets(config) if outlet_names is None else outlet_names
    wanted = set()
    for name in names:
        asset = assets.get(name) or {}
        # Only outlets whose pages fetch layer data in a browser. A QGIS PDF
        # runbook lists `in_layers` too, but it renders them server-side into
        # the document — mirroring them would publish data nothing requests,
        # and it drags genuinely protected layers (kennedy's admin-only `lpss`)
        # into a check they have no business being in.
        fetch_type = (asset.get('config') or {}).get('fetch_type') or ''
        if fetch_type not in CLIENT_FETCHED_OUTLETS:
            continue
        wanted.update(asset.get('in_layers') or [])
    return sorted(wanted)


def plan_current_layers(config: dict, version_path, stub_dir=None,
                        outlet_names=None) -> list:
    """Upload plan for the layer data a published outlet needs to resolve.

    Published outlets live at ``{atlas}/current/outlets/{name}/`` and reference
    their data as ``../../layers/{layer}/{file}``, which resolves to
    ``{atlas}/current/layers/``. Mirroring the referenced layers there is what
    makes one built artifact work unchanged from the box and from CloudFront:
    on disk that relative URL finds the local layer tree, on S3 it finds this
    mirror. No rewrite at publish, no second materialize, no runtime lookup.

    This replaces `bake_data`, which copied the same bytes into *every* outlet
    that referenced them. One shared copy per atlas is strictly less
    duplication, and it removes the failure mode behind #177: there is no
    per-outlet copy that can carry a protected layer out at the outlet's tier.

    Tier filtering is fail-closed and independent of the outlet's own access —
    `federation.layer_access` defaults an undeclared layer to `internal`, the
    opposite of `atlas.py`'s outlet default. A protected layer referenced by a
    public outlet is skipped with a warning rather than mirrored.

    `stub_dir`, when given, receives an empty FeatureCollection for any
    referenced layer with no data file (issue #135). Without it the webmap
    would emit a source URL pointing at nothing; an empty collection loads
    cleanly and keeps the layer in the map and legend.
    """
    import federation
    import atlas_catalog
    import map_style

    import staging_tree
    tree = staging_tree.as_tree(version_path)
    atlas_name = config['name']
    layers = (config.get('dataswale') or {}).get('layers') or []
    layers_dict = {l['name']: l for l in layers if l.get('name')}
    prefix = f"{current_prefix(atlas_name)}/layers"

    plan = []
    for layer_name in outlet_layer_names(config, outlet_names):
        layer = layers_dict.get(layer_name)
        if layer is None:
            logger.warning(f"atlas_store: outlet references undeclared layer "
                           f"'{layer_name}' — not mirroring")
            continue
        if map_style.is_external_cog(layer):
            # The bytes live in the atlas that published them, and the webmap
            # addresses them absolutely rather than through ../../layers/, so
            # there is nothing to mirror here — and a #135 stub would be a lie.
            logger.info(f"atlas_store: layer '{layer_name}' reads an external COG "
                        f"({layer['cog_url']}) — nothing to mirror")
            continue

        access = federation.layer_access(layer)
        if not is_public(access):
            logger.warning(
                f"atlas_store: layer '{layer_name}' is referenced by a published "
                f"outlet but declared access={access} — not mirroring it to the "
                f"public bucket. The outlet will not be able to load it (#177).")
            continue

        found = [f for f in staging_tree.children(tree, f'layers/{layer_name}')
                 if atlas_catalog.is_servable_file(f, layer_name)]
        for filename in found:
            plan.append((tree.source(f'layers/{layer_name}/{filename}'),
                         f"{prefix}/{layer_name}/{filename}",
                         content_type_for(filename)))

        if not found and stub_dir is not None:
            stub = Path(stub_dir) / f"{layer_name}.geojson"
            stub.write_text(json.dumps({'type': 'FeatureCollection', 'features': []}))
            plan.append((stub, f"{prefix}/{layer_name}/{layer_name}.geojson",
                         content_type_for(stub.name)))
            logger.info(f"atlas_store: layer '{layer_name}' has no data file; "
                        f"mirroring an empty FeatureCollection (#135)")
    return plan


def stale_keys(existing: list, planned: list) -> list:
    """Keys present in the bucket that the new publish does not write.

    Deleting these is what makes the current prefix a true mirror of the
    published version — otherwise a removed layer's geojson lingers and keeps
    being served.
    """
    return sorted(set(existing) - set(planned))


# ---------------------------------------------------------------------------
# S3 — boto3 imported lazily, matching the convention elsewhere in python/
# ---------------------------------------------------------------------------

def temporary_urls(config: dict, files, purpose: str, *, expires: int = 3600, client=None):
    """Context manager: short-lived URLs for local files, deleted on exit.

    For a service that fetches a file once by URL and keeps its own copy —
    Google Slides inserting an image. The files are uploaded to
    ``{atlas}/tmp/{purpose}/{stamp}/`` in the outlets bucket (outside the
    ``current/`` mirror, which publish prunes) and handed out as presigned GET
    URLs. Only for files that are public content anyway: slides are
    screenshots of the published pages.

    Yields ``{file name: url}``.
    """
    import contextlib
    import time

    @contextlib.contextmanager
    def _cm():
        s3 = client or _s3()
        bucket = cloud_settings(config)['outlets_bucket']
        prefix = f"{config['name']}/tmp/{purpose}/{int(time.time())}"
        keys, urls = [], {}
        try:
            for path in files:
                path = Path(path)
                key = f"{prefix}/{path.name}"
                s3.upload_file(str(path), bucket, key,
                               ExtraArgs={'ContentType': content_type_for(path.name)})
                keys.append(key)
                urls[path.name] = s3.generate_presigned_url(
                    'get_object', Params={'Bucket': bucket, 'Key': key}, ExpiresIn=expires)
            yield urls
        finally:
            for key in keys:
                try:
                    s3.delete_object(Bucket=bucket, Key=key)
                except Exception as exc:  # a leftover temp object is harmless
                    logger.warning(f"atlas_store: could not delete s3://{bucket}/{key}: {exc}")
    return _cm()


def _s3(region: str = None):
    import boto3
    return boto3.client('s3', region_name=region) if region else boto3.client('s3')


# S3 answers a failed condition with 412 PreconditionFailed, and with 409
# ConditionalRequestConflict when another conditional write to the same key is
# in flight. Callers treat both as "someone else got there first".
PRECONDITION_ERROR_CODES = frozenset({'PreconditionFailed', 'ConditionalRequestConflict'})
MISSING_ERROR_CODES = frozenset({'NoSuchKey', 'NotFound', '404'})


def s3_error_code(exc) -> str:
    """The S3 error code a botocore ClientError carries, or '' for any other exception.

    Read off ``exc.response`` rather than by importing botocore, so callers and
    their tests stay boto3-free.
    """
    response = getattr(exc, 'response', None) or {}
    return str((response.get('Error') or {}).get('Code', ''))


def list_keys(bucket: str, prefix: str, client=None) -> list:
    """Every key under a prefix, paginated."""
    client = client or _s3()
    keys = []
    token = None
    while True:
        kwargs = {'Bucket': bucket, 'Prefix': prefix}
        if token:
            kwargs['ContinuationToken'] = token
        response = client.list_objects_v2(**kwargs)
        keys.extend(item['Key'] for item in response.get('Contents', []))
        if not response.get('IsTruncated'):
            return keys
        token = response.get('NextContinuationToken')


def list_prefixes(bucket: str, prefix: str = '', client=None) -> list:
    """The "directories" directly under a prefix (S3 CommonPrefixes), without
    their trailing slash: ``list_prefixes(b)`` is every top-level name."""
    client = client or _s3()
    found = []
    token = None
    while True:
        kwargs = {'Bucket': bucket, 'Prefix': prefix, 'Delimiter': '/'}
        if token:
            kwargs['ContinuationToken'] = token
        response = client.list_objects_v2(**kwargs)
        found.extend(p['Prefix'][len(prefix):].rstrip('/')
                     for p in response.get('CommonPrefixes', []))
        if not response.get('IsTruncated'):
            return found
        token = response.get('NextContinuationToken')


def upload_plan(bucket: str, plan: list, client=None) -> int:
    """Put every entry of a plan in place. Returns the byte count moved.

    A source that is a local file is uploaded. A source that is already in S3
    (`staging_tree.StagingObject`, the normal case since publish promotes the
    staging catalog) is copied server-side, so no bytes pass through the job;
    the copy keeps the staging object's content type and sha256 metadata.
    """
    import staging_tree
    client = client or _s3()
    total = 0
    for source, key, content_type in plan:
        if isinstance(source, staging_tree.StagingObject):
            client.copy_object(Bucket=bucket, Key=key,
                               CopySource={'Bucket': source.bucket, 'Key': source.key})
            total += source.size
            continue
        client.upload_file(str(source), bucket, key,
                           ExtraArgs={'ContentType': content_type})
        total += Path(source).stat().st_size
    return total


def delete_keys(bucket: str, keys: list, client=None) -> int:
    """Delete keys in batches of 1000 (the API maximum)."""
    if not keys:
        return 0
    client = client or _s3()
    for start in range(0, len(keys), 1000):
        batch = keys[start:start + 1000]
        client.delete_objects(Bucket=bucket,
                              Delete={'Objects': [{'Key': k} for k in batch]})
    return len(keys)


def get_json(bucket: str, key: str, client=None):
    """Read one JSON object, or None if it is not there.

    A missing document is an ordinary answer here — a first publish has no
    catalog to read — so it is not an error. Unreadable JSON is logged and
    treated the same way: a corrupt previous catalog must never take a publish
    down, it only costs the reuse it would have enabled.
    """
    client = client or _s3()
    try:
        response = client.get_object(Bucket=bucket, Key=key)
    except Exception as exc:
        if s3_error_code(exc) in MISSING_ERROR_CODES:
            return None
        raise
    try:
        return json.loads(response['Body'].read().decode('utf-8'))
    except (ValueError, UnicodeDecodeError) as exc:
        logger.warning(f"atlas_store: s3://{bucket}/{key} is not readable JSON "
                       f"({exc}) — treating it as absent")
        return None


def upload_documents(bucket: str, documents: dict, client=None) -> int:
    """Put a ``{key: json-serializable}`` mapping. Returns the byte count."""
    client = client or _s3()
    total = 0
    for key in sorted(documents):
        body = json.dumps(documents[key], indent=2).encode('utf-8')
        client.put_object(Bucket=bucket, Key=key, Body=body,
                          ContentType='application/json')
        total += len(body)
    return total


def write_pointer(bucket: str, atlas_name: str, payload: dict, client=None) -> str:
    """Write the small JSON object describing the published version."""
    client = client or _s3()
    key = pointer_key(atlas_name)
    client.put_object(Bucket=bucket, Key=key,
                      Body=json.dumps(payload, indent=2).encode('utf-8'),
                      ContentType='application/json',
                      CacheControl='no-cache')
    return key


def read_pointer(config: dict, client=None):
    """What `{atlas}/current.json` says is published, or None.

    Replaces resolving the local `CURRENT ->` symlink. The box no longer holds
    a published version, so the pointer object is the only answer to "which
    version is live".
    """
    settings = cloud_settings(config)
    bucket = settings.get('outlets_bucket') or ''
    if not bucket:
        return None
    try:
        return get_json(bucket, pointer_key(config['name']), client=client)
    except Exception as exc:
        logger.warning(f"atlas_store: could not read the current pointer for "
                       f"'{config.get('name')}': {exc}")
        return None


def copy_objects(pairs: list, client=None) -> int:
    """Server-side copy of `(src_bucket, src_key, dst_bucket, dst_key)` tuples.

    Used to re-point the served mirror at an already-archived version: the
    bytes are in S3 already, so a rollback should never download and re-upload
    them.
    """
    client = client or _s3()
    for src_bucket, src_key, dst_bucket, dst_key in pairs:
        client.copy_object(Bucket=dst_bucket, Key=dst_key,
                           CopySource={'Bucket': src_bucket, 'Key': src_key})
    return len(pairs)


def plan_mirror_from_archive(config: dict, items: list, client=None,
                             prefix: str = None) -> list:
    """`(src_bucket, src_key, dst_bucket, dst_key)` to serve a version from its archive.

    Into ``{atlas}/current/`` by default; ``prefix`` names another target (a
    version's own ``{atlas}/{version}/``, see `serve_version_copy`).

    Rebuilds exactly what a publish's mirror holds — the allowlisted public
    outlets and the public layers they reference — but from objects already in
    S3 rather than from a local tree. That is what makes a rollback cheap and
    what makes it possible at all now that the box keeps no version directories.

    The two filters that matter are applied here as well as at publish, because
    a rollback is a publish of an older version as far as the public bucket is
    concerned: protected role-variant subdirectories are pruned
    (`PROTECTED_OUTLET_SUBDIRS`, #177) and a layer reaches the public bucket
    only from the public bucket — a protected layer's archived object is never
    copied across the tier boundary.
    """
    import atlas_catalog
    import federation

    settings = cloud_settings(config)
    atlas_name = config['name']
    public_bucket = settings.get('outlets_bucket') or ''
    prefix = prefix or current_prefix(atlas_name)

    outlets = set(publishable_outlets(config))
    wanted_layers = set(outlet_layer_names(config))
    by_name = {item.get('collection') or item.get('id'): item for item in items}

    plan = []
    for name, item in sorted(by_name.items()):
        if federation.is_outlet_item(item):
            if name not in outlets:
                continue
            archive_prefix = (item.get('properties') or {}).get(
                federation.PREFIX_PROP)
            if not archive_prefix:
                continue
            private_bucket = settings.get('private_bucket') or ''
            for key in list_keys(private_bucket, f"{archive_prefix.rstrip('/')}/",
                                 client=client):
                relative = key[len(archive_prefix.rstrip('/')) + 1:]
                if is_protected_path(relative):
                    continue
                plan.append((private_bucket, key, public_bucket,
                             f"{prefix}/outlets/{name}/{relative}"))
            continue

        if name not in wanted_layers:
            continue
        for src_bucket, key, filename in atlas_catalog.item_source_keys(item):
            if src_bucket != public_bucket:
                logger.warning(
                    f"atlas_store: layer '{name}' is referenced by a published "
                    f"outlet but its data is in the private bucket — not "
                    f"mirroring it (#177).")
                continue
            plan.append((src_bucket, key, public_bucket,
                         f"{prefix}/layers/{name}/{filename}"))
    return plan


def serve_version(config: dict, version: str, items: list, client=None) -> dict:
    """Make an already-published version the one being served.

    Copies its archived objects into `{atlas}/current/`, prunes what the older
    version does not have, and moves the pointer last — the same order a
    publish uses, for the same reason.
    """
    settings = cloud_settings(config)
    atlas_name = config['name']
    bucket = settings['outlets_bucket']
    prefix = current_prefix(atlas_name)

    client = client or _s3()
    plan = plan_mirror_from_archive(config, items, client=client)
    if not plan:
        raise ValueError(f"version {version} of '{atlas_name}' has nothing "
                         f"publicly servable to roll back to")

    existing = list_keys(bucket, f"{prefix}/", client=client)
    copy_objects(plan, client=client)
    removed = delete_keys(bucket, stale_keys(existing, [dst for _, _, _, dst in plan]),
                          client=client)

    write_pointer(bucket, atlas_name, {
        'atlas': atlas_name,
        'version': version,
        'published_at': datetime.datetime.now().isoformat(),
        'outlets': publishable_outlets(config),
        'files': len(plan),
        'rolled_back': True,
    }, client=client)

    invalidation = None
    if settings['invalidate']:
        invalidation = invalidate_current(settings['distribution_id'], atlas_name)

    logger.info(f"atlas_store: now serving {atlas_name} version {version} "
                f"({len(plan)} objects, pruned {removed})")
    return {'status': 'success', 'version': version, 'files': len(plan),
            'pruned': removed, 'invalidation': invalidation}


def serve_version_copy(config: dict, version: str, items: list, client=None) -> dict:
    """Serve a version at its own ``{atlas}/{version}/``, beside ``current/``.

    What ``current/`` holds for this version, built the same way (the same
    outlet allowlist, role-variant pruning and public-layers-only rule) but
    never pruned afterwards and never invalidated: nothing else is ever written
    under a version's prefix, so a page or a printed link into it stays put.
    Server-side copies only. Versions published before this existed have no
    prefix; they are not backfilled (Scot, 2026-11-25).
    """
    atlas_name = config['name']
    prefix = version_prefix(atlas_name, version)
    plan = plan_mirror_from_archive(config, items, client=client, prefix=prefix)
    if not plan:
        # An atlas with no public outlets (cloud.outlets: []) still publishes;
        # its version just has nothing to serve. Rollback, by contrast, refuses
        # an empty version, because it would take the site down.
        logger.info(f"atlas_store: {atlas_name} version {version} has nothing "
                    f"publicly servable; no version copy")
        return {'status': 'empty', 'version': version}
    copied = copy_objects(plan, client=client)
    logger.info(f"atlas_store: serving {atlas_name} version {version} at "
                f"{prefix}/ ({copied} objects)")
    return {'status': 'success', 'version': version, 'prefix': prefix,
            'files': copied}


def invalidate_current(distribution_id: str, atlas_name: str, client=None) -> str:
    """Invalidate the atlas's current prefix in CloudFront.

    Phase 1 left the distribution's default TTL at 5 minutes precisely because
    this was not wired up; with it in place that TTL can be raised.
    """
    return invalidate_paths(distribution_id,
                            [f"/{current_prefix(atlas_name)}/*"],
                            caller_prefix=atlas_name, client=client)


def invalidate_paths(distribution_id: str, paths: list, caller_prefix: str = 'atlas',
                     client=None) -> str:
    """Invalidate an explicit list of CloudFront paths.

    Separate from invalidate_current because the site-wide assets under
    /local/* belong to no atlas (site_assets.py, #181).
    """
    if not distribution_id or not paths:
        return None
    if client is None:
        import boto3
        client = boto3.client('cloudfront')
    response = client.create_invalidation(
        DistributionId=distribution_id,
        InvalidationBatch={
            'Paths': {'Quantity': len(paths), 'Items': list(paths)},
            'CallerReference': f"{caller_prefix}-{datetime.datetime.now().timestamp()}",
        },
    )
    return response['Invalidation']['Id']


# ---------------------------------------------------------------------------
# Orchestration — the only entry point callers should need
# ---------------------------------------------------------------------------

def publish_public_outlets(config: dict, source_path, version: str, client=None) -> dict:
    """Mirror a published version's public outlets to S3.

    Called by ``versioning.publish_new_version`` before ``CURRENT`` is moved.

    **Raises on failure**, which reverses the Phase 2 policy. That policy —
    swallow the error, because the box is still serving and local files are
    still authoritative — was correct exactly as long as its premise held. Now
    that S3 is the source of truth, a publish whose push failed is not a
    publish, and returning success for it would leave the box advertising a
    version the world cannot read. Failing here leaves the previous version
    live, which is the safe outcome.
    """
    settings = cloud_settings(config)
    atlas_name = config['name']
    bucket = settings['bucket']
    prefix = current_prefix(atlas_name)

    import tempfile
    try:
        names = publishable_outlets(config)
        # The stub dir must outlive planning and stay alive through the upload,
        # so it is scoped to the whole push rather than to the planner.
        with tempfile.TemporaryDirectory() as stub_dir:
            plan = plan_publish(config, source_path, names)
            # Layer data the published outlets reference, mirrored to
            # {atlas}/current/layers/ so their relative URLs resolve here the
            # same way they resolve on the box. Part of the *same* plan, which
            # is what makes stale-key pruning cover a layer that stops being
            # referenced — otherwise a removed layer would linger and keep
            # being served.
            layer_plan = plan_current_layers(config, source_path, stub_dir, names)
            plan += layer_plan
            if not plan:
                logger.warning(f"atlas_store: nothing to publish for {atlas_name}")
                return {'status': 'empty', 'outlets': names}

            client = client or _s3()
            logger.info(f"atlas_store: publishing {len(plan)} files for {atlas_name} "
                        f"({', '.join(names)}; {len(layer_plan)} layer object(s)) "
                        f"to s3://{bucket}/{prefix}/")

            existing = list_keys(bucket, f"{prefix}/", client=client)
            moved = upload_plan(bucket, plan, client=client)
            removed = delete_keys(bucket, stale_keys(existing, [key for _, key, _ in plan]),
                                  client=client)

            write_pointer(bucket, atlas_name, {
                'atlas': atlas_name,
                'version': version,
                'published_at': datetime.datetime.now().isoformat(),
                'outlets': names,
                'files': len(plan),
                'layer_objects': len(layer_plan),
            }, client=client)

            invalidation = None
            if settings['invalidate']:
                invalidation = invalidate_current(settings['distribution_id'], atlas_name)

            logger.info(f"atlas_store: published {len(plan)} files ({moved} bytes), "
                        f"pruned {removed}, invalidation={invalidation}")
            return {
                'status': 'success',
                'bucket': bucket,
                'prefix': prefix,
                'version': version,
                'outlets': names,
                'files': len(plan),
                'layer_objects': len(layer_plan),
                'bytes': moved,
                'pruned': removed,
                'invalidation': invalidation,
            }
    except Exception as e:
        logger.error(f"atlas_store: S3 publish failed for {atlas_name}: {e}", exc_info=True)
        raise


# ---------------------------------------------------------------------------
# Phase 3 (#159): source layer data in S3
#
# Layers are written once at an immutable, version-stamped key. A later version
# that did not change a layer points at the same key rather than writing a
# second copy — the same model the local catalog already uses, so the two stay
# describable by one set of Items.
#
# Public-tier layers go to the outlets bucket: it already has OAC, a CloudFront
# distribution, and the CORS rules COG/PMTiles range requests need. Splitting
# source data into its own bucket is #174. Everything else goes to the private
# bucket, where it has no reader until the Phase 4 protected read path.
# ---------------------------------------------------------------------------

def layer_key(atlas_name: str, layer_name: str, version: str, filename: str) -> str:
    """Immutable key for one file of one layer at one version."""
    return f"{atlas_prefix(atlas_name)}/layers/{layer_name}/{version}/{filename}"


def layer_bucket(access, settings: dict) -> str:
    """Which bucket a layer's data belongs in, from its access tiers.

    Fail-closed by construction: only an explicitly public layer can reach the
    public bucket. The tier comes from the catalog Item, where
    ``federation.layer_access`` already defaults a layer with no ``access``
    field to ``internal`` — deliberately the opposite of the outlet default in
    ``atlas.py``, which is how `sqldb` came to read as public.
    """
    # `is_public(None)` is True — normalize_access() defaults a missing tier to
    # public, matching atlas.py. That default must not reach a bucket decision,
    # so an absent or empty tier is treated as private here regardless.
    if access and is_public(access):
        return settings.get('outlets_bucket') or ''
    return settings.get('private_bucket') or ''


def plan_layer_uploads(config: dict, version_path, version: str,
                       layer_assets: dict, layer_versions: dict,
                       access_by_layer: dict) -> list:
    """The full set of objects this version's layers *should* have in S3.

    Returns ``(Path, bucket, key, content_type)`` tuples for **every** layer the
    catalog describes, keyed at the version that actually holds it — the current
    one for a rewrite, an older one for a reuse.

    This is deliberately a description of the desired end state rather than a
    diff. An earlier version planned only the layers written this publish, on
    the reasoning that a reused layer's object already exists. That reasoning
    is wrong at the boundary: reuse is computed against the **local** catalog,
    which knows nothing about what S3 holds. On kennedy's first push every
    layer was "unchanged since the last local version", so every layer was
    skipped and only the catalog documents landed. Caller reconciles this plan
    against what is actually in the bucket.

    Every servable file in the layer directory is included, not just the
    primary one. A webmap asks a raster layer for ``{layer}.tiff.jpg`` while
    the primary file is ``{layer}.tiff``, and an object store holding only the
    primary cannot serve the map.

    A reused layer's bytes are read from *this* version's directory: the
    checksum matched, so the content is identical to what the older version
    holds, and this is the copy known to be present.
    """
    import staging_tree
    atlas_name = config['name']
    settings = cloud_settings(config)
    tree = staging_tree.as_tree(version_path)

    plan = []
    for name in sorted(layer_versions):
        spec = layer_assets.get(name)
        if not spec:
            continue
        bucket = layer_bucket(access_by_layer.get(name), settings)
        if not bucket:
            logger.warning(f"atlas_store: no bucket configured for layer '{name}' "
                           f"(access={access_by_layer.get(name)}) — skipping")
            continue
        for filename in spec.get('files') or [Path(spec['href']).name]:
            rel = f'layers/{name}/{filename}'
            if not tree.is_file(rel):
                logger.warning(f"atlas_store: {rel} named by the catalog but not "
                               f"in staging — skipping")
                continue
            plan.append((tree.source(rel), bucket,
                         layer_key(atlas_name, name, layer_versions[name], filename),
                         content_type_for(filename)))
    return plan


# ---------------------------------------------------------------------------
# Versioned outlet archive (#159, task 6)
#
# The built outlets of every published version, stored the way layers are:
# immutable, version-stamped keys, and an unchanged outlet reuses the previous
# version's prefix rather than writing several hundred objects again.
#
# **Always the private bucket, whatever the outlet's tier.** One outlet
# directory can hold more than one access tier — `html` and `console` emit
# public/, internal/, admin/ and technical/ side by side — so an archive
# routed by the outlet's own `access` would put the admin console in a public
# bucket on the strength of its public variant. That is #177 exactly. The
# public copy is the pruned `current/` mirror, which already handles the split;
# the archive has no public reader and does not need one.
# ---------------------------------------------------------------------------

def archivable_outlets(config: dict) -> list:
    """Outlet assets whose built directory belongs in the version archive.

    Deliberately wider than `publishable_outlets`: no tier filter and no
    `cloud.outlets` allowlist, because nothing here is world-readable. The one
    filter kept is `dataswale.versioned_outlets` — the existing, explicit
    statement of what a version snapshot contains (#131, C9).
    """
    assets = config.get('assets') or {}
    versioned = set((config.get('dataswale') or {}).get('versioned_outlets') or [])
    names = [name for name, asset in assets.items()
             if asset.get('type') == 'outlet'
             and not (versioned and name not in versioned)]
    return sorted(names)


def outlet_prefix(atlas_name: str, outlet_name: str, version: str) -> str:
    """Immutable prefix holding one outlet as built for one version."""
    return f"{atlas_prefix(atlas_name)}/outlets/{outlet_name}/{version}"


def outlet_key(atlas_name: str, outlet_name: str, version: str, relative: str) -> str:
    """Immutable key for one file of one outlet at one version."""
    return f"{outlet_prefix(atlas_name, outlet_name, version)}/{relative}"


def plan_outlet_uploads(config: dict, outlets_root, outlet_specs: dict,
                        outlet_versions: dict, base: str = '') -> list:
    """`(Path, bucket, key, content_type)` for every file of every archived outlet.

    Like `plan_layer_uploads`, this describes the desired end state rather than
    a diff: an outlet reused from an older version is planned at *that*
    version's keys, and the caller reconciles against what the bucket holds.
    Reuse is decided on the local catalog, which knows nothing about S3, so
    planning only what changed would skip everything on a first push.
    """
    import staging_tree
    settings = cloud_settings(config)
    bucket = settings.get('private_bucket') or ''
    atlas_name = config['name']
    tree = staging_tree.as_tree(outlets_root)

    if not bucket:
        logger.warning(f"atlas_store: no private bucket configured — not "
                       f"archiving outlets for {atlas_name}")
        return []

    plan = []
    for name in sorted(outlet_versions):
        spec = outlet_specs.get(name)
        if not spec:
            continue
        for relative in sorted(spec.get('files') or {}):
            rel = f'{base}{name}/{relative}'
            if not tree.is_file(rel):
                logger.warning(f"atlas_store: {rel} named by the catalog but not "
                               f"in staging — skipping")
                continue
            plan.append((tree.source(rel), bucket,
                         outlet_key(atlas_name, name, outlet_versions[name], relative),
                         content_type_for(relative)))
    return plan


def publish_outlet_archive(config: dict, source_path, catalog_summary: dict,
                           client=None) -> dict:
    """Push this version's built outlets to the private archive.

    Reconciled against what the bucket holds rather than against the catalog's
    reuse decision, for the same reason `publish_layer_data` is: reuse is
    computed from the catalog, which knows nothing about S3, so on a first push
    every outlet reads as "unchanged since the last version" and nothing would
    be uploaded. It also self-heals a partially failed earlier publish.

    Keys are immutable and version-stamped, so "present" means "correct" and a
    re-upload is never needed.
    """
    desired = plan_outlet_uploads(
        config, source_path,
        catalog_summary.get('outlet_specs') or {},
        catalog_summary.get('outlet_versions') or {}, base='outlets/')
    if not desired:
        return {'status': 'ok', 'objects': 0, 'bytes': 0, 'already_present': 0,
                'note': 'no built outlets to archive'}

    client = client or _s3()
    bucket = desired[0][1]
    prefix = f"{atlas_prefix(config['name'])}/outlets/"
    try:
        present = set(list_keys(bucket, prefix, client=client))
    except Exception as exc:
        logger.warning(f"atlas_store: could not list s3://{bucket}/{prefix} "
                       f"({exc}); uploading everything")
        present = set()

    plan = [(path, key, content_type) for path, _, key, content_type in desired
            if key not in present]
    skipped = len(desired) - len(plan)
    if not plan:
        return {'status': 'ok', 'objects': 0, 'bytes': 0, 'already_present': skipped,
                'note': 'every outlet object already in place'}

    moved = upload_plan(bucket, plan, client=client)
    logger.info(f"atlas_store: archived {len(plan)} outlet object(s) to "
                f"s3://{bucket}/{prefix} ({skipped} already present)")
    return {'status': 'ok', 'objects': len(plan), 'bytes': moved,
            'already_present': skipped, 'bucket': bucket}


def publish_layer_data(config: dict, source_path, version: str,
                       catalog_summary: dict, client=None) -> dict:
    """Push this version's newly written layers, and its catalog, to S3.

    Runs after ``atlas_catalog.publish_catalog`` and reuses what it already
    computed, so layer files are scanned and checksummed once per publish.

    Unconditional: layer data is the source of truth, and an atlas does not
    get to opt out of writing it. Tier routing still decides *which* bucket,
    and ``layer_bucket`` fails closed, so a layer reaches the public bucket
    only by explicit declaration.

    Raises on failure, for the same reason ``publish_public_outlets`` now does.
    """
    desired = plan_layer_uploads(
        config, source_path, version,
        catalog_summary.get('layer_assets') or {},
        catalog_summary.get('layer_versions') or {},
        catalog_summary.get('access_by_layer') or {})

    if not desired:
        # Nothing to do, and nothing to do it with: return before touching
        # boto3. With the `cloud.layers` gate gone this is the only early exit,
        # and without it a publish with no layer data would demand credentials
        # to discover it had no work — which also made the path untestable in
        # the bare local env.
        return {'status': 'ok', 'objects': 0, 'bytes': 0, 'already_present': 0,
                'note': 'no layer objects to publish'}

    # Reconcile against what the bucket actually holds rather than trusting the
    # local catalog's reuse decision — see plan_layer_uploads. Keys are
    # immutable, so "present" means "correct" and re-uploading is never needed.
    # This also self-heals a partial failure from an earlier publish.
    client = client or _s3()
    plan = []
    skipped = 0
    for bucket in sorted({b for _, b, _, _ in desired}):
        prefix = f"{atlas_prefix(config['name'])}/layers/"
        try:
            present = set(list_keys(bucket, prefix, client=client))
        except Exception as exc:
            logger.warning(f"atlas_store: could not list s3://{bucket}/{prefix} "
                           f"({exc}); uploading everything for that bucket")
            present = set()
        for entry in desired:
            if entry[1] != bucket:
                continue
            if entry[2] in present:
                skipped += 1
            else:
                plan.append(entry)

    if not plan:
        return {'status': 'ok', 'objects': 0, 'bytes': 0, 'already_present': skipped,
                'note': 'every layer object already in place'}

    by_bucket = {}
    for path, bucket, key, content_type in plan:
        by_bucket.setdefault(bucket, []).append((path, key, content_type))

    uploaded_bytes = 0
    errors = []
    for bucket, items in sorted(by_bucket.items()):
        try:
            uploaded_bytes += upload_plan(bucket, items, client=client)
            logger.info(f"atlas_store: uploaded {len(items)} object(s) to "
                        f"s3://{bucket}/")
        except Exception as exc:
            errors.append(f"{bucket}: {exc}")
            logger.error(f"atlas_store: layer push to {bucket} failed: {exc}",
                         exc_info=True)

    return {
        'status': 'error' if errors else 'ok',
        'objects': len(plan),
        'bytes': uploaded_bytes,
        'already_present': skipped,
        'buckets': sorted(by_bucket),
        'errors': errors,
    }
