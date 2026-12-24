"""What each job kind does (atlas_jobs.KINDS), each in its own session.

Every runner is ``(job, report)``; ``report(message)`` adds a progress line to
the job's status (``atlas_jobs.run``).

The same runners serve both consumers; ``target`` changes only how much is
hydrated and how long to wait for a busy atlas:

* ``lambda`` hydrates the job's declared inputs (``asset_inputs``) into an
  empty ``/tmp``, and does not wait: a busy atlas raises ``AtlasLocked`` and
  the message comes back shortly.
* ``box`` hydrates everything. Its workspace persists, so only changed files
  download, and its heavy jobs (QGIS, GDAL, Chromium) are exactly the ones
  the differential check does not cover. It waits a while for the lease,
  because every redelivery counts toward the dead-letter limit.

Heavy imports are lazy so this module loads where QGIS or Dagster are absent.
"""
import asset_inputs
import atlas_session

BOX_LEASE_WAIT = 600.0     # seconds


def _session(job, inputs=None, wanted=None):
    on_box = job.get('target') == 'box'
    label = job['params'].get('asset') or job['params'].get('layer') or ''
    return atlas_session.open_session(
        job['atlas'], purpose=f"job {job['kind']} {label} ({job['id']})".strip(),
        wait=BOX_LEASE_WAIT if on_box else 0.0,
        inputs=None if on_box else inputs, wanted=None if on_box else wanted)


def run_materialize(job, report):
    import atlas
    asset = job['params']['asset']
    with _session(job, inputs=lambda c: asset_inputs.asset_inputs(c, asset)) as session:
        if asset not in (session.config.get('assets') or {}):
            raise ValueError(f"no asset '{asset}' in atlas '{job['atlas']}'")
        return atlas.materialize(session.config, asset)


def run_refresh_layer(job, report):
    import atlas_dagster
    p = job['params']
    layer, mode, cascade = p['layer'], p.get('mode', 'update'), bool(p.get('cascade', True))
    with _session(job, inputs=lambda c: asset_inputs.refresh_layer_job_inputs(
            c, layer, mode, cascade)) as session:
        result = atlas_dagster.refresh_layer(session.config, layer, mode=mode, cascade=cascade)
        if not result.success:
            raise RuntimeError(f"refresh_layer {layer} ({mode}) did not succeed")
        return f"refreshed {layer} ({mode}, cascade={cascade})"


def run_publish(job, report):
    import versioning
    if job.get('target') == 'box':
        # Routed here because the atlas has vector tiles (atlas_jobs.route).
        _rebuild_stale_tiles(job, report)
    # Publish promotes the staging catalog server-side; only the config is read.
    with _session(job, wanted=asset_inputs.wanted(asset_inputs.publish_inputs())) as session:
        return versioning.publish_new_version(session.config)


def stale_tiles_outlets(config, changed_layers, downstream, built):
    """The vector_tiles outlets a publish must rebuild.

    ``downstream(layers)`` names the tiles outlets downstream of those layers
    in the asset graph (atlas_dagster.downstream_of_layers); ``built(outlet)``
    says whether the outlet has every file it should. An outlet never built
    is rebuilt whatever changed.
    """
    stale = set(downstream(changed_layers)) if changed_layers else set()
    for name, asset in (config.get('assets') or {}).items():
        fetch_type = (asset.get('config') or {}).get('fetch_type') or asset.get('fetch_type')
        if fetch_type == 'vector_tiles' and not built(name):
            stale.add(name)
    return sorted(stale)


def _delta_archive_keys(atlas):
    """Every key under the atlas's staging deltas/ in the private bucket. The
    archive (deltas/{layer}/work/) is never hydrated, so it is read here."""
    import atlas_store
    import atlas_workspace
    bucket = atlas_store.cloud_settings({})['private_bucket']
    prefix = atlas_workspace.staging_prefix(atlas) + 'deltas/'
    pages = atlas_store._s3().get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=prefix)
    return [obj['Key'] for page in pages for obj in page.get('Contents', [])]


def _rebuild_stale_tiles(job, report):
    """Rebuild the tiles outlets downstream of layers changed since the last
    publish, in their own session, so the publish that follows promotes them."""
    import atlas_dagster
    import delta_provenance
    import versioning
    with _session(job) as session:
        config = session.config
        tiles = {name: (a.get('config') or {}).get('in_layers') or a.get('in_layers') or []
                 for name, a in config['assets'].items()
                 if ((a.get('config') or {}).get('fetch_type') or a.get('fetch_type')) == 'vector_tiles'}
        tiled_layers = sorted({layer for layers in tiles.values() for layer in layers})
        changed = delta_provenance.layers_changed_since(
            _delta_archive_keys(job['atlas']), delta_provenance.latest_version(config), tiled_layers)
        outlets_dir = versioning.atlas_path(config, 'outlets')

        def built(name):
            return all((outlets_dir / name / f"{layer}.pmtiles").exists() for layer in tiles[name])

        stale = stale_tiles_outlets(
            config, changed,
            lambda layers: atlas_dagster.downstream_of_layers(config, layers, {'vector_tiles'}),
            built)
        if not stale:
            report("Vector tiles are up to date")
            return
        report(f"Rebuilding vector tiles: {', '.join(stale)} (changed: {', '.join(changed) or 'none'})")
        result = atlas_dagster.materialize_assets(config, stale)
        if not result.success:
            raise RuntimeError(f"rebuilding vector tiles {stale} did not succeed")
        report("Vector tiles rebuilt")


def run_slides(job, report):
    import outlets_slides
    p = job['params']
    with _session(job) as session:
        config = session.config
        config['assets']['slides'] = {'type': 'outlet', 'config': {'fetch_type': 'outlet_slides'},
                                      'tour': p['tour'], 'gslides': bool(p.get('gslides'))}
        return outlets_slides.outlet_slides(config, 'slides')


def run_add_layer(job, report):
    import atlas
    p = dict(job['params'])
    layer = p.pop('layer')
    with _session(job, inputs=lambda c: asset_inputs.layer_change_inputs(
            c, layer, asset_inputs.ADD_LAYER_OUTLETS)) as session:
        atlas.add_layer(session.config, layer, **p)
        return f"Layer '{layer}' added and materialized."


def run_edit_layer(job, report):
    import atlas
    layer, changes = job['params']['layer'], job['params']['changes']
    with _session(job, inputs=lambda c: asset_inputs.layer_change_inputs(
            c, layer, atlas.styling_outlets(c, layer) + ['console'])) as session:
        _, materialized = atlas.edit_layer(session.config, layer, changes)
        return f"Layer '{layer}' restyled; rebuilt {', '.join(materialized) or 'nothing'}."


def run_set_federation(job, report):
    import atlas
    p = job['params']
    # Config only: nothing reads `federate` yet, so nothing is re-materialized.
    with _session(job, wanted=asset_inputs.wanted(asset_inputs.ALWAYS)) as session:
        federate = atlas.set_federation(session.config, p['layer'], p['action'], p['entry'])
        return f"'{p['layer']}' reads {len(federate)} federated source(s)."


def run_delete_layer(job, report):
    import atlas
    layer = job['params']['layer']
    # Archives the layer and edits every asset naming it: everything is read.
    with _session(job) as session:
        plan = atlas.delete_layer(session.config, layer)
        return f"Layer '{layer}' deleted; rebuilt {', '.join(plan.get('materialized') or []) or 'nothing'}."


def _publish(job, report, what):
    """Publish a version in its own session, after the one that wrote staging
    has closed: publish promotes what that session wrote back to S3."""
    import versioning
    report(f"Publishing {what}")
    with _session(job, wanted=asset_inputs.wanted(asset_inputs.publish_inputs())) as session:
        result = versioning.publish_new_version(session.config)
    version = result.get('version') if isinstance(result, dict) else result
    report(f"Published version {version}")
    return version


def run_create_atlas(job, report):
    import logging
    import atlas_create
    # Opens its own session: there is no config to hydrate yet.
    message = atlas_create.create(job, report,
                                  wait=BOX_LEASE_WAIT if job.get('target') == 'box' else 0.0)
    # A first version, so current/ exists and the console's links to the
    # published pages work from the start. A failure leaves the atlas made.
    try:
        _publish(job, report, 'the first version')
    except Exception as exc:
        logging.getLogger(__name__).exception(f"first publish of {job['atlas']} failed")
        report(f"Warning: the first publish failed ({exc}); publish from the admin console")
    return message


def run_refresh_console(job, report):
    """Rebuild the console, then publish: the superadmin page's Refresh. The
    console bakes in the outlets and versions it finds, and publishing puts it
    (and the atlas's STAC catalog, and the site catalog) live."""
    import atlas
    report("Rebuilding the console")
    with _session(job, inputs=lambda c: asset_inputs.asset_inputs(c, 'console')) as session:
        if 'console' not in (session.config.get('assets') or {}):
            raise ValueError(f"atlas '{job['atlas']}' has no console asset")
        atlas.materialize(session.config, 'console')
    report("Console rebuilt")
    version = _publish(job, report, 'a new version')
    return f"Console rebuilt and published as {version}"


def run_use_photo(job, report):
    """Add a queued photo to a layer (ingest_queue; params from its ``claim``).

    Safe to run twice: the feature carries the item's id, so a rerun after the
    layer was written only finishes the bookkeeping. A busy atlas propagates
    (the job retries, the item stays claimed); any other failure puts the item
    back in the queue with the reason.
    """
    import os
    import atlas_lock
    import atlas_store
    import dataswale_geojson
    import deltas_geojson
    import ingest_queue
    p, atlas = job['params'], job['atlas']
    layer = p['layer']
    s3, bucket = atlas_store._s3(), atlas_store.cloud_settings({})['private_bucket']
    item = atlas_store.get_json(bucket, ingest_queue.item_key(atlas, ingest_queue.PENDING, p['item']), s3)
    if item is None:
        used = atlas_store.get_json(bucket, ingest_queue.item_key(atlas, ingest_queue.USED, p['item']), s3)
        if used:
            return f"photo {p['item']} was already added"
        raise ValueError(f"photo {p['item']} is not in the queue")
    try:
        photo_bucket = os.environ['ATLAS_DATA_BUCKET']
        with _session(job, inputs=lambda c: asset_inputs.layer_refresh_inputs(layer)) as session:
            config = session.config
            url = ingest_queue.publish_photo(s3, bucket, photo_bucket, item)
            path = dataswale_geojson.layer_as_path(config, layer)
            features = dataswale_geojson.layer_as_featurecollection(config, layer)['features'] \
                if path.exists() else []
            if any((f.get('properties') or {}).get('ingest_id') == item['id'] for f in features):
                report('Already in the layer')
            else:
                feature = ingest_queue.build_feature(config, item, p, url)
                deltas_geojson.write_delta(
                    config, layer, {'type': 'FeatureCollection', 'features': [feature]},
                    'create', source='web_photo' if item['via'] == ingest_queue.WEB else 'email_photo')
                dataswale_geojson.refresh_vector_layer(config, layer)
    except atlas_lock.AtlasLocked:
        raise
    except Exception as exc:
        ingest_queue.release(s3, bucket, atlas, p['item'], error=f'Not added: {exc}'[:300])
        raise
    ingest_queue.finish(s3, bucket, item, p, url)
    return f"added photo to {layer}"


RUNNERS = {
    'use_photo': run_use_photo,
    'create_atlas': run_create_atlas,
    'add_layer': run_add_layer,
    'edit_layer': run_edit_layer,
    'delete_layer': run_delete_layer,
    'set_federation': run_set_federation,
    'materialize': run_materialize,
    'refresh_layer': run_refresh_layer,
    'publish': run_publish,
    'slides': run_slides,
    'refresh_console': run_refresh_console,
}
