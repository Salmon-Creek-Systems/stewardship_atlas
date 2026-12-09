"""Federation v2: finding sources and recording which ones a layer reads (#224).

Three things live here, all read from the STAC documents publish already
writes, none from configs or layer data the consumer can't see:

* **The site catalog**, ``catalog/catalog.json`` in the outlets bucket: a STAC
  Catalog whose children are every published atlas's root Catalog. It is the
  registry of atlases. Each publish rebuilds it from a listing of the bucket
  (``rebuild_site_catalog``), never by patching it, so two publishes at once
  can't drop an atlas, and a lost copy is rebuilt by the next publish or by
  ``scripts/rebuild_site_catalog.py``.
* **A source atlas's federatable layers**, read off its root Catalog's child
  links, which carry ``federation.SUMMARY_KEYS``. Roots published before those
  keys existed are read the slow way, Collection then newest Item.
* **The ``federate`` list on a layer entry**, planned by the pure
  ``plan_federate_change``. Nothing reads that list yet: v2's resolver is
  still to be built, so saving one changes the config and nothing else.

"Available" is provisional: a layer is offered when its latest published
version is public and vector. The source's own opt-in (``share``) is #272's
to add, and the resolver must check it again at read time; this listing is a
convenience, not the access check.

Import-light (stdlib plus ``federation`` and ``atlas_store``), like the rest
of the catalog code.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import re
from urllib.parse import urlparse

import federation

logger = logging.getLogger(__name__)

SITE_CATALOG_PREFIX = 'catalog'
SITE_CATALOG_KEY = f'{SITE_CATALOG_PREFIX}/catalog.json'

# The column picker reads one published sample of a source layer. Past this
# size it gives up and the admin types the column name instead.
COLUMNS_MAX_BYTES = 25 * 1024 * 1024
COLUMNS_SAMPLE = 500

ATLAS_NAME_RE = re.compile(r'^[a-zA-Z][a-zA-Z0-9_]*$')
LAYER_NAME_RE = re.compile(r'^[a-z][a-z0-9_]{0,48}$')

# The alteration kinds `utils.alter_features` applies. The console offers only
# canonicalize (rename) so far, but a hand-written entry may use any of them.
ALTERATION_KINDS = ('canonicalize', 'filter', 'vector_width')


# --------------------------------------------------------------------------- #
# Pure: documents
# --------------------------------------------------------------------------- #

def site_catalog_url(public_base_url: str) -> str:
    return f"{public_base_url.rstrip('/')}/{SITE_CATALOG_KEY}"


def atlas_catalog_base(public_base_url: str, atlas: str) -> str:
    """Base URL of one atlas's catalog directory, with trailing slash."""
    import atlas_store
    return f"{public_base_url.rstrip('/')}/{atlas_store.catalog_prefix(atlas)}/"


def site_entry(atlas_id: str, root: dict) -> dict:
    """What the site catalog records about one atlas, from its root Catalog."""
    entry = {'id': atlas_id, 'title': root.get('title') or atlas_id}
    if root.get('atlas:bbox'):
        entry['bbox'] = list(root['atlas:bbox'])
    return entry


def build_site_catalog(entries: list, public_base_url: str) -> dict:
    """The site Catalog: one child link per atlas, sorted by id.

    Each link carries the atlas's title and, when its root records one, its
    bbox (``atlas:bbox``, STAC order), so the console can list atlases, and
    later show only overlapping ones, without opening each root.
    """
    self_href = site_catalog_url(public_base_url)
    catalog = {
        'stac_version': federation.STAC_VERSION,
        'type': 'Catalog',
        'id': 'fireatlas',
        'description': 'Every published atlas hosted here.',
        'links': [
            {'rel': 'root', 'href': self_href},
            {'rel': 'self', 'href': self_href},
        ],
    }
    for entry in sorted(entries, key=lambda e: e['id']):
        link = {'rel': 'child',
                'href': atlas_catalog_base(public_base_url, entry['id']) + 'catalog.json',
                'title': entry.get('title') or entry['id'],
                'atlas:id': entry['id']}
        if entry.get('bbox'):
            link['atlas:bbox'] = entry['bbox']
        catalog['links'].append(link)
    return catalog


def atlases_from_site_catalog(site: dict) -> list:
    """``[{id, title, bbox?}]`` from a site Catalog's child links."""
    out = []
    for link in (site or {}).get('links') or []:
        if link.get('rel') != 'child' or not link.get('atlas:id'):
            continue
        entry = {'id': link['atlas:id'], 'title': link.get('title') or link['atlas:id']}
        if link.get('atlas:bbox'):
            entry['bbox'] = link['atlas:bbox']
        out.append(entry)
    return out


def _collection_name(href: str) -> str:
    """``./roads/collection.json`` → ``roads``."""
    parts = [p for p in href.split('/') if p and p != '.']
    return parts[-2] if len(parts) >= 2 else ''


def layer_entries_from_root(root: dict) -> list:
    """``[{name, href, ...SUMMARY_KEYS present}]``, one per child link.

    A link without ``atlas:item_type`` comes from a root published before the
    summaries existed; the caller fills it in from the Collection or Item.
    """
    out = []
    for link in (root or {}).get('links') or []:
        if link.get('rel') != 'child':
            continue
        name = _collection_name(link.get('href', ''))
        if not name:
            continue
        entry = {'name': name, 'href': link['href']}
        entry.update({k: link[k] for k in federation.SUMMARY_KEYS if k in link})
        out.append(entry)
    return out


def summaries_from_collection(collection: dict) -> dict:
    """``SUMMARY_KEYS`` from a Collection's ``summaries`` (each a one-item list)."""
    found = {}
    for key, values in ((collection or {}).get('summaries') or {}).items():
        if key in federation.SUMMARY_KEYS and isinstance(values, list) and values:
            found[key] = values[0]
    return found


def summaries_from_item(item: dict) -> dict:
    """The facts an Item published before the summaries existed can still give:
    whether it is an outlet, its layer type and its access. No geometry."""
    props = (item or {}).get('properties') or {}
    if props.get(federation.ITEM_TYPE_PROP) == 'outlet':
        return {'atlas:item_type': 'outlet'}
    found = {'atlas:item_type': 'layer'}
    for key in ('atlas:layer_type', 'atlas:access'):
        if props.get(key):
            found[key] = props[key]
    return found


def federatable_layers(entries: list, geometry_type: str = None) -> list:
    """The layers a consumer layer of ``geometry_type`` may be offered.

    Public, vector layers only. A layer whose geometry is recorded must match;
    one whose geometry isn't (published before it was recorded) is offered,
    marked ``geometry_known: False``, rather than hidden. Same-``layer_def``
    layers sort first: they combine without alterations.
    """
    offered = []
    for entry in entries:
        if entry.get('atlas:item_type') != 'layer':
            continue
        if entry.get('atlas:layer_type') != 'vector':
            continue
        if 'public' not in (entry.get('atlas:access') or []):
            continue
        source_geometry = entry.get('atlas:geometry_type')
        if geometry_type and source_geometry and source_geometry != geometry_type:
            continue
        offered.append({
            'name': entry['name'],
            'geometry_type': source_geometry,
            'geometry_known': bool(source_geometry),
            'layer_def': entry.get('atlas:layer_def'),
        })
    return offered


def sort_for_layer(offered: list, layer_def: str = None) -> list:
    """Same ``layer_def`` first, then by name."""
    return sorted(offered, key=lambda o: (
        not (layer_def and o.get('layer_def') == layer_def), o['name']))


def columns_from_features(fc: dict, sample: int = COLUMNS_SAMPLE) -> list:
    """Property names seen in the first ``sample`` features, in first-seen order."""
    seen = {}
    for feature in ((fc or {}).get('features') or [])[:sample]:
        for key in ((feature or {}).get('properties') or {}):
            seen.setdefault(key, None)
    return list(seen)


# --------------------------------------------------------------------------- #
# Pure: the `federate` list on a layer entry
# --------------------------------------------------------------------------- #

def _validate_alterations(alterations) -> dict:
    if alterations in (None, {}):
        return {}
    if not isinstance(alterations, dict):
        raise ValueError("alterations must be an object")
    unknown = sorted(set(alterations) - set(ALTERATION_KINDS))
    if unknown:
        raise ValueError(f"unknown alteration(s) {unknown}; "
                         f"expected any of {list(ALTERATION_KINDS)}")
    for canon in alterations.get('canonicalize') or []:
        if not isinstance(canon, dict):
            raise ValueError("each canonicalize entry must be an object")
        sources = canon.get('from')
        if (not isinstance(sources, list) or not sources
                or not all(isinstance(s, str) and s for s in sources)):
            raise ValueError("canonicalize 'from' must be a list of column names")
        if not isinstance(canon.get('to'), str) or not canon['to'].strip():
            raise ValueError("canonicalize 'to' must be a column name")
    return alterations


def normalize_entry(entry: dict) -> dict:
    """A checked ``{atlas, layer, alterations?}`` source entry."""
    if not isinstance(entry, dict):
        raise ValueError("a federate entry must be an object")
    atlas, layer = entry.get('atlas'), entry.get('layer')
    if not isinstance(atlas, str) or not ATLAS_NAME_RE.match(atlas):
        raise ValueError(f"invalid source atlas {atlas!r}")
    if not isinstance(layer, str) or not LAYER_NAME_RE.match(layer):
        raise ValueError(f"invalid source layer {layer!r}")
    out = {'atlas': atlas, 'layer': layer}
    alterations = _validate_alterations(entry.get('alterations'))
    if alterations:
        out['alterations'] = alterations
    return out


def _same_source(a: dict, b: dict) -> bool:
    return a.get('atlas') == b.get('atlas') and a.get('layer') == b.get('layer')


def plan_federate_change(current, action: str, entry: dict, own_atlas: str):
    """``(new federate list, changed)`` for one add or remove.

    A source is identified by atlas and layer, so a layer reads any one source
    at most once. Removing a source that isn't there is not an error: the
    console may be showing a list someone else already changed.
    """
    current = list(current or [])
    source = normalize_entry(entry) if action == 'add' else {
        'atlas': (entry or {}).get('atlas'), 'layer': (entry or {}).get('layer')}
    if action == 'add':
        if source['atlas'] == own_atlas:
            raise ValueError("a layer can't federate from its own atlas")
        if any(_same_source(e, source) for e in current):
            raise ValueError(f"already reads {source['atlas']} / {source['layer']}")
        return current + [source], True
    if action == 'remove':
        kept = [e for e in current if not _same_source(e, source)]
        return kept, len(kept) != len(current)
    raise ValueError(f"unknown action {action!r}; expected 'add' or 'remove'")


# --------------------------------------------------------------------------- #
# S3
# --------------------------------------------------------------------------- #

def _settings():
    import atlas_store
    settings = atlas_store.cloud_settings({})
    return settings['outlets_bucket'], settings['public_base_url']


def scan_atlas_roots(bucket: str, client=None) -> dict:
    """``{atlas: root Catalog}`` for every top-level prefix holding one."""
    import atlas_store
    roots = {}
    for name in atlas_store.list_prefixes(bucket, '', client=client):
        if name == SITE_CATALOG_PREFIX or not ATLAS_NAME_RE.match(name):
            continue
        root = atlas_store.get_json(
            bucket, f'{atlas_store.catalog_prefix(name)}/catalog.json', client=client)
        if root and root.get('type') == 'Catalog':
            roots[name] = root
    return roots


def rebuild_site_catalog(bucket: str, public_base_url: str, client=None) -> dict:
    """List the bucket, rebuild the site Catalog and write it. Returns it."""
    import atlas_store
    roots = scan_atlas_roots(bucket, client=client)
    site = build_site_catalog(
        [site_entry(name, root) for name, root in roots.items()], public_base_url)
    atlas_store.upload_documents(bucket, {SITE_CATALOG_KEY: site}, client=client)
    return site


def update_site_catalog(config: dict, client=None) -> dict:
    """Publish's hook. Never raises: a stale registry must not fail a publish."""
    import atlas_store
    try:
        settings = atlas_store.cloud_settings(config)
        site = rebuild_site_catalog(settings['outlets_bucket'],
                                    settings['public_base_url'], client=client)
        count = len(atlases_from_site_catalog(site))
        return {'status': 'ok', 'atlases': count}
    except Exception as exc:  # noqa: BLE001 — reported, not raised
        logger.warning(f"federation_sources: site catalog not updated: {exc}")
        return {'status': 'error', 'error': str(exc)}


def read_site_atlases(bucket: str = None, public_base_url: str = None,
                      client=None) -> list:
    """Every published atlas, from the site Catalog. Built in memory from a
    listing when the site Catalog hasn't been written yet."""
    import atlas_store
    if bucket is None or public_base_url is None:
        bucket, public_base_url = _settings()
    site = atlas_store.get_json(bucket, SITE_CATALOG_KEY, client=client)
    if site is None:
        roots = scan_atlas_roots(bucket, client=client)
        site = build_site_catalog(
            [site_entry(n, r) for n, r in roots.items()], public_base_url)
    return atlases_from_site_catalog(site)


def catalog_key(href: str, atlas: str) -> str:
    """The S3 key behind a catalog href of ``atlas``, or '' if it points elsewhere.

    By path, not by host: documents name whichever public host was configured
    when they were written (fireatlas.org, next.fireatlas.org), and every one
    serves the same bucket at the same path. Only keys under the atlas's own
    catalog prefix are returned, so a document can't steer a read elsewhere.
    """
    import atlas_store
    prefix = atlas_store.catalog_prefix(atlas) + '/'
    if not href:
        return ''
    if href.startswith(('http://', 'https://')):
        key = urlparse(href).path.lstrip('/')
    else:
        key = prefix + (href[2:] if href.startswith('./') else href)
    if not key.startswith(prefix) or '..' in key.split('/'):
        return ''
    return key


def _fill_old_entry(bucket, atlas, entry, client):
    """Summaries for a child link written before they were, from the
    Collection or, failing that, its newest Item."""
    import atlas_store
    key = catalog_key(entry['href'], atlas)
    collection = atlas_store.get_json(bucket, key, client=client) if key else None
    found = summaries_from_collection(collection)
    if not found and collection:
        items = [l['href'] for l in collection.get('links') or [] if l.get('rel') == 'item']
        item_key = catalog_key(items[-1], atlas) if items else ''
        item = atlas_store.get_json(bucket, item_key, client=client) if item_key else None
        found = summaries_from_item(item)
    return dict(entry, **found)


def read_source_layers(atlas: str, bucket: str = None, public_base_url: str = None,
                       client=None) -> list:
    """Every layer and outlet entry in ``atlas``'s latest published root, with
    summaries. [] for an atlas that has never published."""
    import atlas_store
    if not ATLAS_NAME_RE.match(atlas or ''):
        raise ValueError(f"invalid atlas name {atlas!r}")
    if bucket is None or public_base_url is None:
        bucket, public_base_url = _settings()
    client = client or atlas_store._s3()
    prefix = atlas_store.catalog_prefix(atlas)
    root = atlas_store.get_json(bucket, f'{prefix}/catalog.json', client=client)
    entries = layer_entries_from_root(root)
    old = [e for e in entries if 'atlas:item_type' not in e]
    if old:
        with ThreadPoolExecutor(max_workers=8) as pool:
            filled = list(pool.map(
                lambda e: _fill_old_entry(bucket, atlas, e, client), old))
        by_name = {e['name']: e for e in filled}
        entries = [by_name.get(e['name'], e) for e in entries]
    return entries


def read_source_columns(atlas: str, layer: str, bucket: str = None,
                        public_base_url: str = None, client=None) -> dict:
    """``{columns, truncated}`` for a public source layer's latest version.

    Refuses (ValueError) anything ``federatable_layers`` wouldn't offer, so the
    endpoint can't be used to read a layer the listing withholds. A file past
    ``COLUMNS_MAX_BYTES`` isn't read: ``columns`` is empty and ``too_large``
    set, and the admin types the name.
    """
    import atlas_store
    if not LAYER_NAME_RE.match(layer or ''):
        raise ValueError(f"invalid layer name {layer!r}")
    if bucket is None or public_base_url is None:
        bucket, public_base_url = _settings()
    client = client or atlas_store._s3()
    entries = read_source_layers(atlas, bucket, public_base_url, client=client)
    entry = next((e for e in entries if e['name'] == layer), None)
    if entry is None or not federatable_layers([entry]):
        raise ValueError(f"{atlas} / {layer} is not a published public vector layer")

    collection_key = catalog_key(entry['href'], atlas)
    collection = atlas_store.get_json(bucket, collection_key, client=client) \
        if collection_key else None
    items = [l['href'] for l in (collection or {}).get('links') or [] if l.get('rel') == 'item']
    item_key = catalog_key(items[-1], atlas) if items else ''
    item = atlas_store.get_json(bucket, item_key, client=client) if item_key else None
    asset = ((item or {}).get('assets') or {}).get('data') or {}
    s3_href = ((asset.get('alternate') or {}).get('s3') or {}).get('href', '')
    if not s3_href.startswith('s3://'):
        return {'columns': [], 'too_large': False, 'missing': True}
    if (asset.get('file:size') or 0) > COLUMNS_MAX_BYTES:
        return {'columns': [], 'too_large': True}
    data_bucket, _, key = s3_href[len('s3://'):].partition('/')
    # Public layers only (checked above), which publish puts in the outlets
    # bucket; anything else is refused rather than read with our credentials.
    if data_bucket != bucket:
        raise ValueError(f"{atlas} / {layer} is not in the public bucket")
    body = client.get_object(Bucket=data_bucket, Key=key)['Body'].read()
    return {'columns': columns_from_features(json.loads(body)), 'too_large': False}
