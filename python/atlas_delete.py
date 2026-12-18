"""Delete an atlas from the superadmin page (scs-admin only), in two steps.

**Delete** (``soft_delete``) takes it offline and keeps its data:

* every key under ``{atlas}/`` in the **outlets bucket** goes (``current/``,
  each served version, the atlas's STAC catalog, ``current.json``), so its
  public pages are gone;
* its row in the **site catalog** (``catalog/catalog.json``) goes, rebuilt from
  a listing as every publish does (``federation_sources.rebuild_site_catalog``);
* ``{atlas}/deleted.json`` in the private bucket marks it deleted (who, when).
  The private tree (staging with its config, layers, deltas, versions, jobs)
  is untouched. STAC has no "deleted" state (the Version extension's
  ``deprecated`` means superseded, still valid), hence the marker.

A deleted atlas is listed as deleted, can't be published (``/publish`` checks
the marker), and keeps its name, so ``/create`` can't take it. **Restore**
removes the marker; publishing puts it back online.

**Delete permanently** (``delete_atlas``), only for an atlas already deleted,
removes everything under ``{atlas}/`` in both buckets, then its People-panel
invites, and the marker last, so a pass that stops half way can resume.

What stays even then, and why:

* Both buckets are versioned, so a delete leaves delete markers and the old
  objects remain as noncurrent versions (365 days private, 90 days outlets).
  That is the last undo; this module never deletes versions.
* The atlas's Cognito groups: the API has no ``DeleteGroup`` permission, and
  an empty group is harmless (a new atlas with the same name reuses it).
* ``{atlas}@fireatlas.org`` on the SES receipt rule, and any
  ``configuration/{atlas}.geojson`` in git: neither is reachable from the API.
* CloudFront's cache: the API may not invalidate, so ``invalidate`` is best
  effort and the result says whether it happened (pages expire on their own).

Refused: names in ``config_checks.ACTIVE_ATLASES`` (take it out of that list
first: the active list is checked by tests and drives the Cognito groups), and
an atlas whose lease is held, because a running job would write back into the
prefix being deleted.

A large atlas can take longer than one API request may run (60 s), so both
deletes work within ``budget_s`` and report ``done: False``; calling again
carries on where it stopped (they delete whatever is still listed).

Import-light: callers pass the S3 client.
"""
import logging
import re
import time

import atlas_store
import config_checks

logger = logging.getLogger(__name__)

NAME_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
BATCH = 1000          # list page size and delete_objects maximum
DEFAULT_BUDGET_S = 40
MARKER = 'deleted.json'


class DeleteError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def check_deletable(name, client, private_bucket, clock=time.time):
    """Raise DeleteError unless ``name`` may be deleted now."""
    import atlas_lock
    if not name or not NAME_RE.match(name) or name.lower() in atlas_store.RESERVED_SITE_SEGMENTS:
        raise DeleteError(f'Not an atlas name: {name!r}')
    if name in config_checks.ACTIVE_ATLASES:
        raise DeleteError(f'{name} is an active atlas (config_checks.ACTIVE_ATLASES). '
                          'Take it out of that list before deleting it.', 409)
    holder = atlas_lock.describe(client, private_bucket, name)
    if holder is not None and not atlas_lock._expired(holder, clock()):
        raise DeleteError(f'{name} is busy ({holder.get("purpose") or "a job"} by '
                          f'{holder.get("owner", "someone")}). Try again when it finishes.', 409)


def marker_key(name):
    return f'{name}/{MARKER}'


def deleted_info(name, client=None, bucket=None):
    """The deleted marker (``{deleted_at, deleted_by}``), or None if ``name``
    isn't marked deleted."""
    bucket = bucket or atlas_store.cloud_settings({})['private_bucket']
    return atlas_store.get_json(bucket, marker_key(name), client=client)


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _delete_some(client, bucket, prefix, deadline, clock, keep=()):
    """Delete keys under ``prefix`` (except ``keep``) a page at a time until
    none are left or the deadline passes. Returns ``(deleted, finished)``."""
    deleted = 0
    while True:
        page = client.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=BATCH)
        keys = [item['Key'] for item in page.get('Contents', []) if item['Key'] not in keep]
        if not keys:
            if page.get('IsTruncated'):
                raise DeleteError(f'More than {BATCH} kept keys under {prefix}?', 500)
            return deleted, True
        response = client.delete_objects(
            Bucket=bucket, Delete={'Objects': [{'Key': k} for k in keys], 'Quiet': True})
        errors = response.get('Errors') or []
        if errors:
            first = errors[0]
            raise DeleteError(f"S3 refused to delete {first.get('Key')}: "
                              f"{first.get('Code')} {first.get('Message', '')}".strip(), 502)
        deleted += len(keys)
        if not page.get('IsTruncated'):
            return deleted, True   # that was the last page: don't leave a pass with nothing to do
        if clock() >= deadline:
            return deleted, False


def _offline(name, client, outlets_bucket, public_base_url, distribution_id):
    """After the published copy is gone: the site catalog and CloudFront.
    Each step is logged, never fatal."""
    import federation_sources
    notes = {}
    try:
        federation_sources.rebuild_site_catalog(outlets_bucket, public_base_url, client=client)
        notes['site_catalog'] = 'rebuilt'
    except Exception as exc:
        logger.error(f'delete {name}: site catalog rebuild failed: {exc}')
        notes['site_catalog'] = f'not rebuilt: {exc}'
    try:
        notes['invalidation'] = atlas_store.invalidate_paths(
            distribution_id, [f'/{name}/*'], caller_prefix=f'delete-{name}') or 'skipped'
    except Exception as exc:
        # Expected today: the API role has no cloudfront:CreateInvalidation.
        logger.warning(f'delete {name}: CloudFront invalidation failed: {exc}')
        notes['invalidation'] = 'not allowed; cached pages expire on their own'
    return notes


def _drop_invites(name, client, private_bucket):
    import atlas_users
    notes = {}
    try:
        invites = atlas_users.read_invites(client, private_bucket)
        dropped = 0
        for email in list(invites):
            if name in invites[email]:
                del invites[email][name]
                dropped += 1
            if not invites[email]:
                del invites[email]
        if dropped:
            atlas_users.write_invites(invites, client, private_bucket)
        notes['people_invites_removed'] = dropped
    except Exception as exc:
        logger.error(f'delete {name}: invite cleanup failed: {exc}')
        notes['people_invites_removed'] = f'not cleaned: {exc}'
    return notes


def _staging_exists(name, client, private_bucket):
    return bool(client.list_objects_v2(Bucket=private_bucket, Prefix=f'{name}/staging/atlas.geojson',
                                       MaxKeys=1).get('Contents'))


def soft_delete(name, client, settings=None, deleted_by='', budget_s=DEFAULT_BUDGET_S,
                clock=time.monotonic, wall_clock=time.time):
    """Take ``name`` offline and mark it deleted, keeping its data (see the
    module docstring). Returns ``{'atlas', 'done', 'deleted': {bucket: n}, ...}``;
    when ``done`` is False, call again."""
    settings = settings or atlas_store.cloud_settings({})
    private_bucket, outlets_bucket = settings['private_bucket'], settings['outlets_bucket']
    check_deletable(name, client, private_bucket, clock=wall_clock)
    marker = deleted_info(name, client, private_bucket)
    if marker is None:
        if not _staging_exists(name, client, private_bucket):
            raise DeleteError(f'There is no atlas named {name}.', 404)
        # Marked first: from here on it is "deleted" even if the unpublish
        # below takes several passes.
        atlas_store.upload_documents(private_bucket, {marker_key(name): {
            'deleted_at': _now(), 'deleted_by': deleted_by}}, client=client)
    deadline = clock() + budget_s
    n, finished = _delete_some(client, outlets_bucket, f'{name}/', deadline, clock)
    if not finished:
        return {'atlas': name, 'done': False, 'deleted': {outlets_bucket: n}}
    result = {'atlas': name, 'done': True, 'deleted': {outlets_bucket: n}, 'kept': private_bucket}
    result.update(_offline(name, client, outlets_bucket, settings['public_base_url'],
                           settings.get('distribution_id')))
    logger.info(f'delete {name}: offline and marked deleted {result}')
    return result


def restore(name, client, settings=None):
    """Unmark a deleted atlas. Its published copy is gone: publish to put it
    back online."""
    settings = settings or atlas_store.cloud_settings({})
    private_bucket = settings['private_bucket']
    if not name or not NAME_RE.match(name):
        raise DeleteError(f'Not an atlas name: {name!r}')
    if deleted_info(name, client, private_bucket) is None:
        raise DeleteError(f'{name} isn\'t deleted.', 409)
    client.delete_object(Bucket=private_bucket, Key=marker_key(name))
    logger.info(f'delete {name}: restored')
    return {'atlas': name, 'restored': True}


def delete_atlas(name, client, settings=None, budget_s=DEFAULT_BUDGET_S, clock=time.monotonic,
                 wall_clock=time.time):
    """Delete ``name`` permanently, everything under ``{name}/`` in both buckets
    (see the module docstring). Only for an atlas already deleted (marked).
    Returns ``{'atlas', 'done', 'deleted': {bucket: n}, ...}``; when ``done``
    is False, call again."""
    settings = settings or atlas_store.cloud_settings({})
    private_bucket, outlets_bucket = settings['private_bucket'], settings['outlets_bucket']
    check_deletable(name, client, private_bucket, clock=wall_clock)
    if deleted_info(name, client, private_bucket) is None:
        if _staging_exists(name, client, private_bucket):
            raise DeleteError(f'Delete {name} first; it can be deleted permanently once it '
                              'is marked deleted.', 409)
        raise DeleteError(f'There is no atlas named {name}.', 404)
    prefix = f'{name}/'
    deadline = clock() + budget_s
    deleted = {}
    # Public copy first (normally already gone), then the private tree. The
    # marker goes last, so a pass that stops half way finds it still deleted.
    for bucket in (outlets_bucket, private_bucket):
        keep = (marker_key(name),) if bucket == private_bucket else ()
        n, finished = _delete_some(client, bucket, prefix, deadline, clock, keep=keep)
        deleted[bucket] = n
        if not finished:
            logger.info(f'delete {name}: {deleted} so far, continuing on the next call')
            return {'atlas': name, 'done': False, 'deleted': deleted}
    result = {'atlas': name, 'done': True, 'deleted': deleted}
    result.update(_drop_invites(name, client, private_bucket))
    result.update(_offline(name, client, outlets_bucket, settings['public_base_url'],
                           settings.get('distribution_id')))
    client.delete_object(Bucket=private_bucket, Key=marker_key(name))
    deleted[private_bucket] += 1
    logger.info(f'delete {name}: permanently deleted {result}')
    return result
