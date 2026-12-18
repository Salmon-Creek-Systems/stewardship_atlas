"""Tell CloudFront where a published version's private part lives.

documents/development/versions_and_access_design.md. A version is usable at
every tier: its public files are served from the outlets bucket, and its
private outlets and layers from where publish already archived them, at
stamped keys in the private bucket, to the atlas's members. The viewer
function (infrastructure/cdk/functions/viewer_request.js, rule 9) finds them
in a CloudFront KeyValueStore that this module writes at publish:

    {atlas}/{version}/outlets   {"private_webmap": stamp, "console/internal": stamp}
    {atlas}/{version}/layers    {"private_notes": stamp}
    {atlas}/current/outlets     the same, for the current version
    {atlas}/current/layers
    {atlas}/layers              {"private_notes": "internal"}  (stamped URLs, as STAC names them)

A stamp is the version whose archive holds the bytes: an unchanged outlet or
layer points at an older version's keys, as the catalog does. Nothing is
copied for private files.

What is private: an outlet that isn't published (``atlas_store.publishable_outlets``:
no declared ``public``, so undeclared ``sqldb`` too), less the tools that only
act on staging; the members console inside a public console outlet; a layer
whose data went to the private bucket (``atlas_store.layer_bucket``). Every
non-public tier means members (``admin`` included: there is no admin-only
data), so the tier written is ``internal``.

``{atlas}/layers`` maps a name to a tier, not a stamp: if a layer's access
changed between versions, its older stamps route by today's tier. Accepted.

Pure planning here (testable without AWS); ``write_entries`` does the I/O,
with the boto3 client that needs ``awscrt`` (KeyValueStore requests are signed
with SigV4A).
"""
import json
import logging
import os
import time

logger = logging.getLogger(__name__)

# CloudFront KeyValueStore limit on one value.
VALUE_LIMIT = 1024
MEMBERS = 'internal'

# Outlets that act on staging and are not part of a version.
TOOL_FETCH_TYPES = frozenset({'webedit', 'config_editor', 'biochar_webedit', 's3_upload'})
# Outlets whose directory holds role variants; the members one is `internal/`.
CONSOLE_FETCH_TYPES = frozenset({'console'})


def _fetch_type(asset: dict) -> str:
    return (asset.get('fetch_type') or (asset.get('config') or {}).get('fetch_type') or '')


def private_outlets(config: dict, outlet_versions: dict) -> dict:
    """``{route name: stamp}`` for the version's private outlet directories."""
    import atlas_store
    assets = config.get('assets') or {}
    public = set(atlas_store.publishable_outlets(config))
    entries = {}
    for name, stamp in sorted(outlet_versions.items()):
        asset = assets.get(name) or {}
        fetch_type = _fetch_type(asset)
        if fetch_type in TOOL_FETCH_TYPES:
            continue
        if name not in public:
            entries[name] = stamp
        elif fetch_type in CONSOLE_FETCH_TYPES:
            entries[f'{name}/{MEMBERS}'] = stamp
    return entries


def private_layers(config: dict, layer_versions: dict, access_by_layer: dict) -> dict:
    """``{layer: stamp}`` for the version's layers whose data is private."""
    import atlas_store
    settings = atlas_store.cloud_settings(config)
    private_bucket = settings.get('private_bucket')
    return {name: stamp for name, stamp in sorted(layer_versions.items())
            if atlas_store.layer_bucket(access_by_layer.get(name), settings) == private_bucket}


def _value(mapping: dict, key: str) -> str:
    text = json.dumps(mapping, separators=(',', ':'), sort_keys=True)
    if len(text.encode('utf-8')) > VALUE_LIMIT:
        raise ValueError(
            f"member_routes: {key} is {len(text.encode())} bytes, over the "
            f"KeyValueStore's {VALUE_LIMIT}; split it before publishing")
    return text


def version_entries(atlas: str, version: str, outlets: dict, layers: dict) -> dict:
    """KeyValueStore entries for one published version (not ``current``)."""
    return {
        f'{atlas}/{version}/outlets': _value(outlets, f'{atlas}/{version}/outlets'),
        f'{atlas}/{version}/layers': _value(layers, f'{atlas}/{version}/layers'),
        f'{atlas}/layers': _value({name: MEMBERS for name in layers}, f'{atlas}/layers'),
    }


def current_entries(atlas: str, outlets: dict, layers: dict) -> dict:
    """Entries that make a version's private part current. Written whole each
    publish, so nothing stale survives from the previous version."""
    return {
        f'{atlas}/current/outlets': _value(outlets, f'{atlas}/current/outlets'),
        f'{atlas}/current/layers': _value(layers, f'{atlas}/current/layers'),
    }


def plan(config: dict, version: str, catalog_summary: dict) -> tuple:
    """``(version entries, current entries)`` for a publish."""
    outlets = private_outlets(config, catalog_summary.get('outlet_versions') or {})
    layers = private_layers(config, catalog_summary.get('layer_versions') or {},
                            catalog_summary.get('access_by_layer') or {})
    atlas = config['name']
    return version_entries(atlas, version, outlets, layers), current_entries(atlas, outlets, layers)


def kvs_arn() -> str:
    return os.environ.get('ATLAS_KVS_ARN', '')


def write_entries(entries: dict, arn: str = None, client=None, attempts: int = 5) -> dict:
    """Put ``entries`` in the KeyValueStore in one batch.

    Every write names the store's current ETag; a concurrent publish of another
    atlas changes it, so a conflict is retried with a fresh one.
    """
    arn = arn if arn is not None else kvs_arn()
    if not entries:
        return {'status': 'ok', 'keys': 0}
    if not arn:
        logger.info("member_routes: no ATLAS_KVS_ARN; private parts not routed")
        return {'status': 'skipped', 'keys': 0}
    if client is None:
        import boto3
        client = boto3.client('cloudfront-keyvaluestore', region_name='us-east-1')
    puts = [{'Key': k, 'Value': v} for k, v in sorted(entries.items())]
    for attempt in range(attempts):
        etag = client.describe_key_value_store(KvsARN=arn)['ETag']
        try:
            client.update_keys(KvsARN=arn, IfMatch=etag, Puts=puts)
            return {'status': 'ok', 'keys': len(puts)}
        except Exception as exc:
            code = getattr(exc, 'response', {}).get('Error', {}).get('Code', '')
            if code not in ('ConflictException', 'PreconditionFailed') or attempt == attempts - 1:
                raise
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError('unreachable')


def current_from_version(atlas: str, version: str, arn: str = None, client=None) -> dict:
    """Make an already-published version's private part current (rollback).

    Copies its ``{atlas}/{version}/…`` entries to ``{atlas}/current/…``. A
    version published before member routes existed has none, so current's are
    emptied: its private part isn't served (no backfill, by design).
    """
    arn = arn if arn is not None else kvs_arn()
    if not arn:
        logger.info("member_routes: no ATLAS_KVS_ARN; private parts not routed")
        return {'status': 'skipped', 'keys': 0}
    if client is None:
        import boto3
        client = boto3.client('cloudfront-keyvaluestore', region_name='us-east-1')
    entries = {}
    for kind in ('outlets', 'layers'):
        try:
            value = client.get_key(KvsARN=arn, Key=f'{atlas}/{version}/{kind}')['Value']
        except Exception as exc:
            code = getattr(exc, 'response', {}).get('Error', {}).get('Code', '')
            if code != 'ResourceNotFoundException':
                raise
            value = '{}'
        entries[f'{atlas}/current/{kind}'] = value
    return write_entries(entries, arn=arn, client=client)
