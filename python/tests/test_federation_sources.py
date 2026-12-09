"""Federation v2 source discovery and the `federate` list (#224).

Catalogs are built by the real `atlas_catalog.publish_catalog` from a tmpdir
staging tree and written to an in-memory bucket, so the site catalog, the
layer listing and the column sample read exactly what publish writes.

    cd python && python -m pytest tests/test_federation_sources.py -v
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

import atlas_catalog as AC
import atlas_store
import federation as F
import federation_sources as FS
from fake_s3 import FakeS3

OUT = 'OUT'
PRIV = 'PRIV'
CDN = 'https://cdn.example.org'
V1 = '2026-12-01'
BBOX = {'north': 38.6, 'south': 38.4, 'east': -122.9, 'west': -123.1}

KENNEDY_LAYERS = [
    {'name': 'watertanks', 'geometry_type': 'point', 'layer_def': 'watertanks',
     'access': ['public']},
    {'name': 'tanks_private', 'geometry_type': 'point', 'access': ['admin']},
    {'name': 'roads', 'geometry_type': 'linestring', 'access': ['public']},
    {'name': 'hillshade', 'geometry_type': 'raster', 'access': ['public']},
    {'name': 'cisterns', 'geometry_type': 'point', 'access': ['public']},
]


def _features(props_list):
    return {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'properties': props,
         'geometry': {'type': 'Point', 'coordinates': [-123.0, 38.5]}}
        for props in props_list]}


def _publish(tmp_path, fake, atlas, layers):
    """Publish one atlas's catalog, and its public layer files, into `fake`."""
    staging = tmp_path / atlas / 'staging'
    for layer in layers:
        d = staging / 'layers' / layer['name']
        d.mkdir(parents=True)
        if layer.get('geometry_type') == 'raster':
            (d / f"{layer['name']}.tiff").write_bytes(b'TIFF')
        else:
            fc = _features([{'name': 'a', 'gallons': 500}, {'name': 'b', 'owner': 'x'}])
            (d / f"{layer['name']}.geojson").write_text(json.dumps(fc))
    config = {
        'name': atlas,
        'data_root': str(tmp_path),
        'cloud': {'outlets_bucket': OUT, 'private_bucket': PRIV,
                  'public_base_url': CDN, 'outlets': []},
        'dataswale': {'bbox': BBOX, 'layers': layers},
    }
    summary = AC.publish_catalog(config, staging, V1, client=fake, bucket=OUT)
    atlas_store.upload_documents(OUT, summary['documents'], client=fake)
    # The layer bytes, where each Item's alternate.s3 href says they are.
    for name, spec in summary['layer_assets'].items():
        bucket = atlas_store.layer_bucket(summary['access_by_layer'][name],
                                          config['cloud'])
        key = atlas_store.layer_key(atlas, name, V1, os.path.basename(spec['href']))
        fake.put_object(Bucket=bucket, Key=key, Body=open(spec['path'], 'rb').read())
    return config


@pytest.fixture
def published(tmp_path):
    fake = FakeS3()
    _publish(tmp_path, fake, 'kennedy', KENNEDY_LAYERS)
    _publish(tmp_path, fake, 'scvfd', [
        {'name': 'watertanks', 'geometry_type': 'point', 'access': ['public']}])
    # Not atlases: a site-asset prefix and a prefix with no catalog.
    fake.put_object(Bucket=OUT, Key='local/css/console_new.css', Body=b'')
    fake.put_object(Bucket=OUT, Key='oldthing/current/index.html', Body=b'')
    return fake


# --------------------------------------------------------------------------- #
# What publish writes
# --------------------------------------------------------------------------- #

def test_layer_summaries_reach_the_collection_and_the_root_link(published):
    root = atlas_store.get_json(OUT, 'kennedy/catalog/catalog.json', client=published)
    links = {FS._collection_name(l['href']): l for l in root['links'] if l['rel'] == 'child'}
    assert links['watertanks']['atlas:geometry_type'] == 'point'
    assert links['watertanks']['atlas:layer_def'] == 'watertanks'
    assert links['watertanks']['atlas:access'] == ['public']
    assert links['hillshade']['atlas:layer_type'] == 'raster'
    assert root['atlas:bbox'] == [-123.1, 38.4, -122.9, 38.6]

    collection = atlas_store.get_json(
        OUT, 'kennedy/catalog/watertanks/collection.json', client=published)
    assert collection['summaries']['atlas:geometry_type'] == ['point']


def test_a_reused_item_still_gets_fresh_summaries(published, tmp_path):
    """Summaries describe the layer now: a second publish with unchanged data
    reuses the Item but rewrites the Collection and root with new access."""
    layers = [dict(l) for l in KENNEDY_LAYERS]
    layers[0]['access'] = ['internal']
    config = {'name': 'kennedy', 'data_root': str(tmp_path),
              'cloud': {'outlets_bucket': OUT, 'private_bucket': PRIV,
                        'public_base_url': CDN, 'outlets': []},
              'dataswale': {'bbox': BBOX, 'layers': layers}}
    summary = AC.publish_catalog(config, tmp_path / 'kennedy' / 'staging', '2026-12-02',
                                 client=published, bucket=OUT)
    assert 'watertanks' in summary['reused_layers']
    atlas_store.upload_documents(OUT, summary['documents'], client=published)
    entries = {e['name']: e for e in FS.read_source_layers(
        'kennedy', OUT, CDN, client=published)}
    assert entries['watertanks']['atlas:access'] == ['internal']


# --------------------------------------------------------------------------- #
# The site catalog
# --------------------------------------------------------------------------- #

def test_site_catalog_lists_every_atlas_with_a_root(published):
    site = FS.rebuild_site_catalog(OUT, CDN, client=published)
    atlases = FS.atlases_from_site_catalog(site)
    assert [a['id'] for a in atlases] == ['kennedy', 'scvfd']
    assert atlases[0]['bbox'] == [-123.1, 38.4, -122.9, 38.6]
    child = [l for l in site['links'] if l['rel'] == 'child'][0]
    assert child['href'] == f'{CDN}/kennedy/catalog/catalog.json'
    assert atlas_store.get_json(OUT, FS.SITE_CATALOG_KEY, client=published) == site


def test_site_catalog_does_not_list_itself(published):
    FS.rebuild_site_catalog(OUT, CDN, client=published)
    again = FS.rebuild_site_catalog(OUT, CDN, client=published)
    assert 'catalog' not in [a['id'] for a in FS.atlases_from_site_catalog(again)]


def test_read_site_atlases_builds_in_memory_before_the_first_write(published):
    assert atlas_store.get_json(OUT, FS.SITE_CATALOG_KEY, client=published) is None
    assert [a['id'] for a in FS.read_site_atlases(OUT, CDN, client=published)] == \
        ['kennedy', 'scvfd']


def test_update_site_catalog_never_raises():
    class Broken:
        def list_objects_v2(self, **kw):
            raise RuntimeError('S3 is down')
    config = {'name': 'x', 'cloud': {'outlets_bucket': OUT, 'public_base_url': CDN}}
    result = FS.update_site_catalog(config, client=Broken())
    assert result['status'] == 'error'


def test_list_prefixes_pages_over_common_prefixes():
    fake = FakeS3(page_size=2)
    for name in ('a', 'b', 'c', 'd', 'e'):
        fake.put_object(Bucket=OUT, Key=f'{name}/x.json', Body=b'{}')
    fake.put_object(Bucket=OUT, Key='top.json', Body=b'{}')
    assert atlas_store.list_prefixes(OUT, client=fake) == ['a', 'b', 'c', 'd', 'e']


# --------------------------------------------------------------------------- #
# Which layers are offered
# --------------------------------------------------------------------------- #

def test_only_public_vector_layers_of_the_same_geometry_are_offered(published):
    entries = FS.read_source_layers('kennedy', OUT, CDN, client=published)
    offered = FS.federatable_layers(entries, 'point')
    assert sorted(o['name'] for o in offered) == ['cisterns', 'watertanks']
    lines = FS.federatable_layers(entries, 'linestring')
    assert [o['name'] for o in lines] == ['roads']


def test_same_layer_def_sorts_first():
    offered = [{'name': 'a_tanks', 'layer_def': None},
               {'name': 'z_tanks', 'layer_def': 'watertanks'}]
    assert [o['name'] for o in FS.sort_for_layer(offered, 'watertanks')] == \
        ['z_tanks', 'a_tanks']


def test_a_root_from_before_summaries_falls_back_to_collection_and_item(published):
    """Strip the new fields, as an atlas last published before this change."""
    key = 'kennedy/catalog/catalog.json'
    root = atlas_store.get_json(OUT, key, client=published)
    for link in root['links']:
        for k in F.SUMMARY_KEYS:
            link.pop(k, None)
    atlas_store.upload_documents(OUT, {key: root}, client=published)
    for name in ('watertanks', 'tanks_private', 'roads', 'hillshade', 'cisterns'):
        ckey = f'kennedy/catalog/{name}/collection.json'
        collection = atlas_store.get_json(OUT, ckey, client=published)
        collection.pop('summaries', None)
        atlas_store.upload_documents(OUT, {ckey: collection}, client=published)

    entries = FS.read_source_layers('kennedy', OUT, CDN, client=published)
    offered = FS.federatable_layers(entries, 'point')
    # Geometry is unknown, so every public vector layer is offered, marked so.
    assert sorted(o['name'] for o in offered) == ['cisterns', 'roads', 'watertanks']
    assert not any(o['geometry_known'] for o in offered)


def test_catalog_hrefs_map_by_path_whatever_the_host():
    assert FS.catalog_key('https://fireatlas.org/kennedy/catalog/roads/r-1.json', 'kennedy') == \
        'kennedy/catalog/roads/r-1.json'
    assert FS.catalog_key('https://next.fireatlas.org/kennedy/catalog/roads/collection.json',
                          'kennedy') == 'kennedy/catalog/roads/collection.json'
    assert FS.catalog_key('./roads/collection.json', 'kennedy') == \
        'kennedy/catalog/roads/collection.json'
    # Outside the atlas's own catalog: refused.
    assert FS.catalog_key('https://fireatlas.org/scvfd/catalog/x.json', 'kennedy') == ''
    assert FS.catalog_key('./../../scvfd/catalog/x.json', 'kennedy') == ''
    assert FS.catalog_key('https://fireatlas.org/kennedy/staging/atlas.geojson', 'kennedy') == ''


def test_documents_written_under_another_host_still_resolve(published, tmp_path):
    """Read with a base URL other than the one the documents were written
    under, as the laptop (next.) reads what prod (fireatlas.org) wrote."""
    entries = FS.read_source_layers('kennedy', OUT, 'https://elsewhere.example',
                                    client=published)
    assert 'watertanks' in [o['name'] for o in FS.federatable_layers(entries, 'point')]
    found = FS.read_source_columns('kennedy', 'watertanks', OUT, 'https://elsewhere.example',
                                   client=published)
    assert found['columns'] == ['name', 'gallons', 'owner']


def test_an_unpublished_atlas_offers_nothing(published):
    assert FS.read_source_layers('nosuch', OUT, CDN, client=published) == []


def test_source_atlas_name_is_checked():
    with pytest.raises(ValueError):
        FS.read_source_layers('../kennedy', OUT, CDN, client=FakeS3())


# --------------------------------------------------------------------------- #
# Columns
# --------------------------------------------------------------------------- #

def test_columns_come_from_the_published_layer(published):
    found = FS.read_source_columns('kennedy', 'watertanks', OUT, CDN, client=published)
    assert found['columns'] == ['name', 'gallons', 'owner']


def test_columns_of_a_withheld_layer_are_refused(published):
    with pytest.raises(ValueError):
        FS.read_source_columns('kennedy', 'tanks_private', OUT, CDN, client=published)


def test_columns_of_a_large_layer_are_not_read(published, monkeypatch):
    monkeypatch.setattr(FS, 'COLUMNS_MAX_BYTES', 10)
    found = FS.read_source_columns('kennedy', 'watertanks', OUT, CDN, client=published)
    assert found == {'columns': [], 'too_large': True}


# --------------------------------------------------------------------------- #
# The federate list
# --------------------------------------------------------------------------- #

RENAME = {'canonicalize': [{'from': ['gallons'], 'to': 'capacity'}]}


def test_add_appends_a_checked_entry():
    federate, changed = FS.plan_federate_change(
        None, 'add', {'atlas': 'kennedy', 'layer': 'watertanks', 'alterations': RENAME},
        own_atlas='scvfd')
    assert changed
    assert federate == [{'atlas': 'kennedy', 'layer': 'watertanks', 'alterations': RENAME}]


def test_empty_alterations_are_left_out():
    federate, _ = FS.plan_federate_change(
        [], 'add', {'atlas': 'kennedy', 'layer': 'watertanks', 'alterations': {}},
        own_atlas='scvfd')
    assert federate == [{'atlas': 'kennedy', 'layer': 'watertanks'}]


def test_a_source_is_read_once():
    current = [{'atlas': 'kennedy', 'layer': 'watertanks'}]
    with pytest.raises(ValueError, match='already'):
        FS.plan_federate_change(current, 'add', {'atlas': 'kennedy', 'layer': 'watertanks',
                                                 'alterations': RENAME}, own_atlas='scvfd')


def test_own_atlas_is_refused():
    with pytest.raises(ValueError, match='own atlas'):
        FS.plan_federate_change([], 'add', {'atlas': 'scvfd', 'layer': 'roads'},
                                own_atlas='scvfd')


def test_remove_drops_only_that_source_and_keeps_order():
    current = [{'atlas': 'a', 'layer': 'x'}, {'atlas': 'b', 'layer': 'x'},
               {'atlas': 'a', 'layer': 'y'}]
    federate, changed = FS.plan_federate_change(
        current, 'remove', {'atlas': 'b', 'layer': 'x'}, own_atlas='scvfd')
    assert changed
    assert federate == [{'atlas': 'a', 'layer': 'x'}, {'atlas': 'a', 'layer': 'y'}]


def test_removing_a_missing_source_changes_nothing():
    federate, changed = FS.plan_federate_change(
        [{'atlas': 'a', 'layer': 'x'}], 'remove', {'atlas': 'b', 'layer': 'x'},
        own_atlas='scvfd')
    assert not changed and federate == [{'atlas': 'a', 'layer': 'x'}]


@pytest.mark.parametrize('entry', [
    {'atlas': '../x', 'layer': 'roads'},
    {'atlas': 'kennedy', 'layer': 'Roads'},
    {'atlas': 'kennedy', 'layer': 'roads', 'alterations': {'rename': {}}},
    {'atlas': 'kennedy', 'layer': 'roads',
     'alterations': {'canonicalize': [{'from': 'gallons', 'to': 'capacity'}]}},
    {'atlas': 'kennedy', 'layer': 'roads',
     'alterations': {'canonicalize': [{'from': ['gallons'], 'to': ' '}]}},
])
def test_bad_entries_are_refused(entry):
    with pytest.raises(ValueError):
        FS.plan_federate_change([], 'add', entry, own_atlas='scvfd')


def test_unknown_action_is_refused():
    with pytest.raises(ValueError):
        FS.plan_federate_change([], 'replace', {'atlas': 'a', 'layer': 'x'}, own_atlas='b')
