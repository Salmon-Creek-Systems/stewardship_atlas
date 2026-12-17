"""Delete a whole atlas: its published copy, its private tree, and its place in
the site catalog. Used by the superadmin page (scs-admin only).

What goes:

* every key under ``{atlas}/`` in the **outlets bucket** (``current/``, each
  served version, the atlas's STAC catalog, ``current.json``), first, so the
  public copy disappears before anything else;
* every key under ``{atlas}/`` in the **private bucket** (staging with its
  config, layers, deltas and outlets, archived versions, jobs);
* its row in the **site catalog** (``catalog/catalog.json``), rebuilt from a
  listing as every publish does (``federation_sources.rebuild_site_catalog``);
* pending People-panel invites to it (``_people/invites.json``).

What stays, and why:

* Both buckets are versioned, so a delete leaves delete markers and the old
  objects remain as noncurrent versions (365 days private, 90 days outlets).
  That is the undo; this module never deletes versions.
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

A large atlas can take longer than one API request may run (60 s), so
``delete_atlas`` works within ``budget_s`` and reports ``done: False``; calling
it again carries on where it stopped (it deletes whatever is still listed).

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


def _delete_some(client, bucket, prefix, deadline, clock):
    """Delete keys under ``prefix`` a page at a time until none are left or the
    deadline passes. Returns ``(deleted, finished)``."""
    deleted = 0
    while True:
        page = client.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=BATCH)
        keys = [item['Key'] for item in page.get('Contents', [])]
        if not keys:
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


def _finish(name, client, private_bucket, outlets_bucket, public_base_url, distribution_id):
    """The cleanup after the last key is gone. Each step is logged, never fatal."""
    import atlas_users
    import federation_sources
    notes = {}
    try:
        federation_sources.rebuild_site_catalog(outlets_bucket, public_base_url, client=client)
        notes['site_catalog'] = 'rebuilt'
    except Exception as exc:
        logger.error(f'delete {name}: site catalog rebuild failed: {exc}')
        notes['site_catalog'] = f'not rebuilt: {exc}'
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
    try:
        notes['invalidation'] = atlas_store.invalidate_paths(
            distribution_id, [f'/{name}/*'], caller_prefix=f'delete-{name}') or 'skipped'
    except Exception as exc:
        # Expected today: the API role has no cloudfront:CreateInvalidation.
        logger.warning(f'delete {name}: CloudFront invalidation failed: {exc}')
        notes['invalidation'] = 'not allowed; cached pages expire on their own'
    return notes


def delete_atlas(name, client, settings=None, budget_s=DEFAULT_BUDGET_S, clock=time.monotonic,
                 wall_clock=time.time):
    """Delete ``name`` (see the module docstring). Returns
    ``{'atlas', 'done', 'deleted': {bucket: n}, ...}``; when ``done`` is False,
    call again."""
    settings = settings or atlas_store.cloud_settings({})
    private_bucket, outlets_bucket = settings['private_bucket'], settings['outlets_bucket']
    check_deletable(name, client, private_bucket, clock=wall_clock)
    prefix = f'{name}/'
    if not any(client.list_objects_v2(Bucket=b, Prefix=prefix, MaxKeys=1).get('Contents')
               for b in (outlets_bucket, private_bucket)):
        raise DeleteError(f'There is no atlas named {name}.', 404)
    deadline = clock() + budget_s
    deleted = {}
    # Public copy first: if this stops half way, nothing is still being served
    # from a half-deleted private tree.
    for bucket in (outlets_bucket, private_bucket):
        n, finished = _delete_some(client, bucket, prefix, deadline, clock)
        deleted[bucket] = n
        if not finished:
            logger.info(f'delete {name}: {deleted} so far, continuing on the next call')
            return {'atlas': name, 'done': False, 'deleted': deleted}
    result = {'atlas': name, 'done': True, 'deleted': deleted}
    result.update(_finish(name, client, private_bucket, outlets_bucket,
                          settings['public_base_url'], settings.get('distribution_id')))
    logger.info(f'delete {name}: done {result}')
    return result
