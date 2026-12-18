"""The superadmin page: deployment-wide views for SCS developers and operators.

An atlas's admin console works on one atlas; this page works across all of
them, so it belongs to no atlas. It is served by the API (``GET /superadmin``,
the page, and ``GET /superadmin/atlases``, its data), like the usage report,
and for the same reason: routes that name no atlas and are not in
``atlas_auth.ROUTE_ROLES`` are scs-admin only, so the page and its data are
gated by the existing auth without any new CloudFront behavior or bucket.
The viewer function sends ``/superadmin`` to ``/api/superadmin``.

Import-light: no boto3 here; callers pass the S3 client.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

import atlas_store
import config_checks

logger = logging.getLogger(__name__)

# What makes a top-level prefix of the private bucket an atlas: its staging
# source. Other prefixes there (_people, usage, shared, ...) have none.
STAGING_SOURCE = 'staging/atlas.geojson'


def _iso(value):
    return value.isoformat() if hasattr(value, 'isoformat') else value


def atlas_summary(name, client, private_bucket, outlets_bucket):
    """One atlas's row, or None if ``name`` is not an atlas."""
    try:
        head = client.head_object(Bucket=private_bucket, Key=f"{name}/{STAGING_SOURCE}")
    except Exception as exc:
        if atlas_store.s3_error_code(exc) in atlas_store.MISSING_ERROR_CODES:
            return None
        raise
    pointer = atlas_store.get_json(outlets_bucket, atlas_store.pointer_key(name),
                                   client=client) or {}
    deleted = atlas_store.get_json(private_bucket, f"{name}/deleted.json", client=client)
    return {
        'name': name,
        'active': name in config_checks.ACTIVE_ATLASES,
        # Deleted but kept (atlas_delete.soft_delete): {deleted_at, deleted_by}.
        'deleted': deleted,
        'staging_modified': _iso(head.get('LastModified')),
        'current_version': pointer.get('version'),
        'published_at': pointer.get('published_at'),
        'links': {
            'public_console': f"/{name}/current/outlets/console/public/",
            'admin_console': f"/{name}/staging/outlets/console/admin/",
        },
    }


def list_atlases(client, private_bucket, outlets_bucket, workers=16):
    """Every atlas in this deployment: active ones first, then by name, deleted
    (kept) ones last."""
    names = atlas_store.list_prefixes(private_bucket, client=client)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = pool.map(lambda n: atlas_summary(n, client, private_bucket, outlets_bucket),
                        names)
        found = [row for row in rows if row]
    return sorted(found, key=lambda row: (bool(row['deleted']), not row['active'], row['name']))
