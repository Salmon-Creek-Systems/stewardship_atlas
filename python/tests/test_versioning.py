import json
import os
import sys
import unittest
from unittest import mock
from pathlib import Path
import shutil
import tempfile

# Add the python directory to the Python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

import atlas_store
import atlas_workspace
import versioning
from versioning import atlas_path, atlas_file
from fake_s3 import FakeS3
import staging_catalog


def publish_new_version(config, version=None, *, client, **kwargs):
    """Publish the way production does: from the staging catalog in S3.

    These tests build staging as a local directory, so first do what session
    write-back does — put every file in the private bucket's staging prefix
    with its sha256, drop what was removed, and rebuild the staging catalog —
    then publish with no local source at all.
    """
    staging = Path(config['data_root']) / config['name'] / 'staging'
    prefix = atlas_workspace.staging_prefix(config['name'])
    settings = atlas_store.cloud_settings(config)
    private, outlets = settings['private_bucket'], settings['outlets_bucket']
    local = set()
    for path in sorted(staging.rglob('*')):
        if path.is_file() and not path.is_symlink():
            rel = path.relative_to(staging).as_posix()
            local.add(rel)
            client.put_object(Bucket=private, Key=prefix + rel, Body=path.read_bytes(),
                              Metadata={'sha256': atlas_workspace.sha256_file(path)})
    for (b, k) in list(client.objects):
        if b == private and k.startswith(prefix) and k[len(prefix):] not in local:
            del client.objects[(b, k)]
    staging_catalog.rebuild(client, outlets, private, config['name'])
    return versioning.publish_new_version(config, version, client=client, **kwargs)

class TestVersioning(unittest.TestCase):
    def setUp(self):
        # Create a temporary directory for testing
        self.test_dir = tempfile.mkdtemp()
        self.test_config = {
            "name": "test_atlas",
            "data_root": self.test_dir
        }

    def tearDown(self):
        # Clean up the temporary directory
        shutil.rmtree(self.test_dir)

    def test_atlas_path(self):
        """Test that atlas_path correctly constructs paths"""
        # Test with default version
        path = atlas_path(self.test_config)
        expected_path = Path(self.test_dir) / "test_atlas" / "staging"
        self.assertEqual(path, expected_path)

        # Test with custom version
        path = atlas_path(self.test_config, version="prod")
        expected_path = Path(self.test_dir) / "test_atlas" / "prod"
        self.assertEqual(path, expected_path)

        # Test with local path
        path = atlas_path(self.test_config, local_path="data/input")
        expected_path = Path(self.test_dir) / "test_atlas" / "staging" / "data" / "input"
        self.assertEqual(path, expected_path)

        # Test with both custom version and local path
        path = atlas_path(self.test_config, local_path="data/output", version="prod")
        expected_path = Path(self.test_dir) / "test_atlas" / "prod" / "data" / "output"
        self.assertEqual(path, expected_path)

    def test_atlas_file(self):
        """Test that atlas_file correctly creates directories and files"""
        # Test creating a new file
        test_path = Path(self.test_dir) / "test_atlas" / "staging" / "test.txt"
        with atlas_file(test_path, 'w') as f:
            f.write("test content")
        
        # Verify file exists and has correct content
        self.assertTrue(test_path.exists())
        with open(test_path, 'r') as f:
            self.assertEqual(f.read(), "test content")

        # Test reading an existing file
        with atlas_file(test_path, 'r') as f:
            content = f.read()
            self.assertEqual(content, "test content")

        # Test creating a file in a deep directory structure
        deep_path = Path(self.test_dir) / "test_atlas" / "staging" / "deep" / "nested" / "file.txt"
        with atlas_file(deep_path, 'w') as f:
            f.write("deep content")
        
        # Verify deep directory structure was created
        self.assertTrue(deep_path.exists())
        with open(deep_path, 'r') as f:
            self.assertEqual(f.read(), "deep content")

OUT = 'OUT'
PRIV = 'PRIV'


def make_atlas(root: Path, versioned_outlets=None):
    """A minimal staging tree: one layer, a deltas tree with its work/ archive,
    two built outlets, atlas_config.json, and a CURRENT symlink to a prior
    version — which publish must now leave alone."""
    staging = root / 'testatlas' / 'staging'
    (staging / 'layers' / 'roads').mkdir(parents=True)
    (staging / 'layers' / 'roads' / 'roads.geojson').write_text('{"features": []}')
    (staging / 'deltas' / 'roads' / 'work').mkdir(parents=True)
    (staging / 'deltas' / 'roads' / 'pending__1__create.geojson').write_text('{}')
    (staging / 'deltas' / 'roads' / 'work' / 'applied__0__create.geojson').write_text('{}')
    for outlet in ('webmap', 'runbook'):
        (staging / 'outlets' / outlet).mkdir(parents=True)
        (staging / 'outlets' / outlet / 'index.html').write_text(outlet)

    # Shaped like a *built* atlas_config.json, not like a source geojson.
    # `bbox` and `layers` are written by atlas.create_config() at build time
    # (atlas.py:190), so every config publish_new_version actually receives has
    # them. A fixture without them is simpler than production in precisely the
    # dimension the catalog cares about, which is how this file used to pass
    # while publish_catalog raised KeyError underneath a bare except.
    dataswale = {
        'versions': [],
        'layers': [{'name': 'roads', 'access': ['public']}],
        'bbox': {'north': 39.5, 'south': 39.4, 'east': -123.7, 'west': -123.8},
    }
    if versioned_outlets is not None:
        dataswale['versioned_outlets'] = versioned_outlets
    config = {
        'name': 'testatlas', 'data_root': str(root), 'dataswale': dataswale,
        'assets': {
            'webmap': {'type': 'outlet', 'access': ['public'],
                       'in_layers': ['roads'], 'config': {'fetch_type': 'webmap'}},
            'runbook': {'type': 'outlet', 'access': ['admin']},
        },
        'cloud': {'outlets_bucket': OUT,
                  'private_bucket': PRIV, 'public_base_url': 'https://cdn.example.org',
                  'invalidate': False},
    }
    (staging / 'atlas_config.json').write_text(json.dumps(config))

    prior = root / 'testatlas' / '0000-00-00'
    prior.mkdir()
    (root / 'testatlas' / 'CURRENT').symlink_to(prior)
    return config


class TestPublishNewVersion(unittest.TestCase):
    """Publish writes a STAC version to S3 and nothing to local disk.

    A version used to be a `shutil.copytree` of staging plus a repointed
    CURRENT symlink. Under the session model compute happens in a workspace the
    next session re-hydrates from S3, so a local snapshot would be an
    unreferenced copy that write-back never sends anywhere. The version is now
    a Catalog naming immutable objects, and `current.json` plus the
    `{atlas}/current/` mirror replace the symlink.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.client = FakeS3()
        self.addCleanup(self.tmp.cleanup)

    def publish(self, versioned_outlets=None, version='v1', config=None):
        config = config or make_atlas(self.root, versioned_outlets)
        return config, publish_new_version(config, version=version,
                                           client=self.client)

    def keys(self, bucket, prefix=''):
        """Keys publish wrote: excludes the staging tree and the staging
        catalog, which are write-back's (set up by the publish helper)."""
        return sorted(k for (b, k) in self.client.objects
                      if b == bucket and k.startswith(prefix)
                      and '/staging/' not in k and not k.startswith('testatlas/catalog/staging'))

    def test_an_outlet_with_no_declared_access_is_left_out_of_the_public_copy(self):
        config = make_atlas(self.root)
        del config['assets']['webmap']['access']
        publish_new_version(config, version='v1', client=self.client)
        self.assertEqual([k for k in self.keys(OUT) if '/outlets/webmap/' in k], [])

    def test_publish_lists_the_atlas_in_the_site_catalog(self):
        """#224: the registry of atlases follows each atlas's root Catalog."""
        _, result = self.publish()
        self.assertEqual(result['site_catalog']['status'], 'ok')
        import federation_sources
        site = json.loads(self.client.get_object(
            Bucket=OUT, Key=federation_sources.SITE_CATALOG_KEY)['Body'].read())
        self.assertEqual([a['id'] for a in federation_sources.atlases_from_site_catalog(site)],
                         ['testatlas'])

    # -- nothing local ----------------------------------------------------

    def test_no_version_directory_is_created(self):
        self.publish()
        children = {p.name for p in (self.root / 'testatlas').iterdir()}
        self.assertEqual(children, {'staging', 'CURRENT', '0000-00-00'},
                         'publish must not snapshot staging onto local disk')

    def test_current_is_left_alone(self):
        """The box no longer serves a published version, so there is nothing
        for the symlink to point at. Moving it would be a stopgap that the
        cutover deletes."""
        config = make_atlas(self.root)
        current = self.root / 'testatlas' / 'CURRENT'
        before = current.resolve()
        self.publish(config=config)
        self.assertTrue(current.is_symlink())
        self.assertEqual(current.resolve(), before)

    def test_staging_is_untouched(self):
        """Publish deletes nothing: the delta history (pending + work/ archive)
        stays in staging, which is where it now lives permanently rather than
        being copied into each version."""
        self.publish()
        staging = self.root / 'testatlas' / 'staging'
        self.assertTrue((staging / 'deltas' / 'roads' / 'work' /
                         'applied__0__create.geojson').exists())
        self.assertTrue((staging / 'deltas' / 'roads' /
                         'pending__1__create.geojson').exists())
        self.assertTrue((staging / 'layers' / 'roads' / 'roads.geojson').exists())

    def test_the_config_is_not_rewritten(self):
        """The version list comes from the catalog now, so publish no longer
        edits atlas_config.json — which under a session would have carried the
        edit back into S3 staging."""
        config, _ = self.publish()
        on_disk = json.loads((self.root / 'testatlas' / 'staging' /
                              'atlas_config.json').read_text())
        self.assertEqual(on_disk['dataswale']['versions'], [])

    # -- what lands in S3 -------------------------------------------------

    def test_layer_objects_land_at_immutable_version_stamped_keys(self):
        self.publish()
        self.assertIn('testatlas/layers/roads/v1/roads.geojson',
                      self.keys(OUT, 'testatlas/layers/'))

    def test_outlets_are_archived_privately_whatever_their_tier(self):
        """One outlet directory can hold several access tiers (#177), so the
        archive is never routed by the outlet's own access."""
        self.publish()
        archive = self.keys(PRIV, 'testatlas/outlets/')
        self.assertEqual(archive, ['testatlas/outlets/runbook/v1/index.html',
                                   'testatlas/outlets/webmap/v1/index.html'])
        self.assertEqual(self.keys(OUT, 'testatlas/outlets/'), [],
                         'the archive must never reach the public bucket')

    def test_versioned_outlets_still_filters_the_archive(self):
        self.publish(versioned_outlets=['webmap'])
        self.assertEqual(self.keys(PRIV, 'testatlas/outlets/'),
                         ['testatlas/outlets/webmap/v1/index.html'])

    def test_catalog_documents_land_at_the_stable_prefix(self):
        self.publish()
        documents = self.keys(OUT, 'testatlas/catalog/')
        self.assertIn('testatlas/catalog/catalog.json', documents)
        self.assertIn('testatlas/catalog/roads/roads-v1.json', documents)
        self.assertIn('testatlas/catalog/versions/v1/catalog.json', documents)
        self.assertIn('testatlas/catalog/webmap/webmap-v1.json', documents)

    def test_the_public_mirror_and_pointer_are_written(self):
        self.publish()
        self.assertIn('testatlas/current/outlets/webmap/index.html',
                      self.keys(OUT, 'testatlas/current/'))
        self.assertIn('testatlas/current/layers/roads/roads.geojson',
                      self.keys(OUT, 'testatlas/current/'))
        pointer = atlas_store.get_json(OUT, 'testatlas/current.json',
                                       client=self.client)
        self.assertEqual(pointer['version'], 'v1')

    def test_a_protected_outlet_stays_out_of_the_mirror(self):
        self.publish()
        self.assertNotIn('testatlas/current/outlets/runbook/index.html',
                         self.keys(OUT, 'testatlas/current/'))

    def test_the_summary_reports_what_was_published(self):
        _, result = self.publish()
        self.assertEqual(result['version'], 'v1')
        self.assertEqual(result['catalog']['written_layers'], ['roads'])
        self.assertEqual(sorted(result['catalog']['written_outlets']),
                         ['runbook', 'webmap'])
        self.assertEqual(result['catalog']['versions'], ['v1'])

    # -- ordering ---------------------------------------------------------

    def test_a_failed_object_push_writes_no_catalog(self):
        """Ordering contract: objects first, documents second, pointer last.

        A catalog naming bytes that never arrived is worse than no catalog —
        it makes a broken version look published. Failing before the documents
        leaves the previous version live, which is the safe outcome.
        """
        config = make_atlas(self.root)
        with mock.patch('atlas_store.publish_layer_data',
                        side_effect=RuntimeError('bucket unreachable')):
            with self.assertRaises(RuntimeError):
                publish_new_version(config, version='v1', client=self.client)

        self.assertEqual(self.keys(OUT, 'testatlas/catalog/'), [])
        self.assertEqual(self.keys(OUT, 'testatlas/current.json'), [])

    def test_a_reported_layer_error_is_raised_not_logged(self):
        """publish_layer_data collects per-bucket failures and returns them.
        Returning `status: error` and continuing would publish a catalog over
        objects that are not there."""
        config = make_atlas(self.root)
        with mock.patch('atlas_store.publish_layer_data',
                        return_value={'status': 'error', 'errors': ['OUT: boom']}):
            with self.assertRaises(RuntimeError):
                publish_new_version(config, version='v1', client=self.client)
        self.assertEqual(self.keys(OUT, 'testatlas/catalog/'), [])

    def test_a_failed_mirror_leaves_the_pointer_where_it_was(self):
        config = make_atlas(self.root)
        publish_new_version(config, version='v1', client=self.client)

        with mock.patch('atlas_store.publish_public_outlets',
                        side_effect=RuntimeError('bucket unreachable')):
            with self.assertRaises(RuntimeError):
                publish_new_version(config, version='v2', client=self.client)

        pointer = atlas_store.get_json(OUT, 'testatlas/current.json',
                                       client=self.client)
        self.assertEqual(pointer['version'], 'v1',
                         'the previous version stays live')

    # -- member routes (versions_and_access_design.md) -------------------

    def test_member_routes_are_written_version_then_current_then_mirror(self):
        """The version's entries name only archived objects, so they go with the
        documents; current's make the private part live, so they go just
        before the mirror and pointer move."""
        order = []
        real_mirror = atlas_store.publish_public_outlets

        def write_entries(entries):
            order.append('current' if any('/current/' in k for k in entries) else 'version')
            return {'status': 'ok', 'keys': len(entries)}

        def mirror(*args, **kwargs):
            order.append('mirror')
            return real_mirror(*args, **kwargs)

        with mock.patch('member_routes.write_entries', side_effect=write_entries), \
                mock.patch('atlas_store.publish_public_outlets', side_effect=mirror):
            _, result = self.publish()
        self.assertEqual(order, ['version', 'current', 'mirror'])
        self.assertEqual(result['member_routes']['current']['status'], 'ok')

    def test_a_failed_member_route_write_leaves_the_previous_version_live(self):
        config = make_atlas(self.root)
        publish_new_version(config, version='v1', client=self.client)
        with mock.patch('member_routes.write_entries',
                        side_effect=RuntimeError('store unreachable')):
            with self.assertRaises(RuntimeError):
                publish_new_version(config, version='v2', client=self.client)
        pointer = atlas_store.get_json(OUT, 'testatlas/current.json', client=self.client)
        self.assertEqual(pointer['version'], 'v1')

    # -- reuse ------------------------------------------------------------

    def test_a_second_publish_with_no_changes_uploads_no_new_objects(self):
        """The redundancy the catalog exists to remove. westport's ten
        versions were ten full copies; the tenth should have been a document.
        """
        config = make_atlas(self.root)
        publish_new_version(config, version='v1', client=self.client)
        before = set(self.client.objects)
        uploads_before = len([c for c in self.client.calls if c[0] == 'upload_file'])

        result = publish_new_version(config, version='v2', client=self.client)

        self.assertEqual(result['catalog']['written_layers'], [])
        self.assertEqual(result['catalog']['reused_layers'], ['roads'])
        self.assertEqual(sorted(result['catalog']['reused_outlets']),
                         ['runbook', 'webmap'])
        # Besides documents, only v2's served copy is new, and it is made by
        # server-side copies of objects already in S3: no bytes are uploaded.
        new_objects = {k for k in set(self.client.objects) - before}
        self.assertTrue(all('/catalog/' in key or key.endswith('current.json')
                            or key.startswith('testatlas/v2/')
                            for _, key in new_objects),
                        f'only documents and the v2 copy should be new, got {sorted(new_objects)}')
        uploads_after = len([c for c in self.client.calls if c[0] == 'upload_file'])
        self.assertEqual(uploads_after, uploads_before)

    def test_an_edited_layer_is_rewritten_at_the_new_version(self):
        config = make_atlas(self.root)
        publish_new_version(config, version='v1', client=self.client)
        (self.root / 'testatlas' / 'staging' / 'layers' / 'roads' /
         'roads.geojson').write_text('{"features": [1]}')

        result = publish_new_version(config, version='v2', client=self.client)

        self.assertEqual(result['catalog']['written_layers'], ['roads'])
        self.assertIn('testatlas/layers/roads/v2/roads.geojson',
                      self.keys(OUT, 'testatlas/layers/'))
        self.assertIn('testatlas/layers/roads/v1/roads.geojson',
                      self.keys(OUT, 'testatlas/layers/'))

    def test_republishing_the_same_version_is_idempotent(self):
        """Keys are immutable and version-stamped, so a retried publish
        reconciles against what is there rather than failing on 'exists'."""
        config = make_atlas(self.root)
        publish_new_version(config, version='v1', client=self.client)
        before = set(self.client.objects)
        publish_new_version(config, version='v1', client=self.client)
        self.assertEqual(set(self.client.objects), before)


class TestVersionServedAtItsOwnPrefix(unittest.TestCase):
    """Every publish is also served at {atlas}/{version}/, the box's URL shape,
    so a page or a printed link into a version keeps showing that version."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.client = FakeS3()
        self.addCleanup(self.tmp.cleanup)
        self.config = make_atlas(self.root)

    def publish(self, version, edit=None):
        if edit is not None:
            (self.root / 'testatlas' / 'staging' / 'layers' / 'roads' /
             'roads.geojson').write_text(edit)
        return publish_new_version(self.config, version=version, client=self.client)

    def keys(self, prefix):
        return sorted(k for (b, k) in self.client.objects
                      if b == OUT and k.startswith(prefix))

    def test_a_version_holds_what_current_holds(self):
        self.publish('v1')
        relative = lambda prefix: [k[len(prefix):] for k in self.keys(prefix)]
        self.assertEqual(relative('testatlas/v1/'), relative('testatlas/current/'))
        self.assertIn('testatlas/v1/outlets/webmap/index.html', self.keys('testatlas/v1/'))
        self.assertIn('testatlas/v1/layers/roads/roads.geojson', self.keys('testatlas/v1/'))

    def test_a_protected_outlet_stays_out_of_the_version(self):
        self.publish('v1')
        self.assertNotIn('testatlas/v1/outlets/runbook/index.html',
                         self.keys('testatlas/v1/'))

    def test_a_later_publish_leaves_an_older_version_alone(self):
        self.publish('v1')
        v1_roads = self.client.objects[(OUT, 'testatlas/v1/layers/roads/roads.geojson')]
        self.publish('v2', edit='{"features": [1]}')
        self.assertEqual(self.client.objects[(OUT, 'testatlas/v1/layers/roads/roads.geojson')],
                         v1_roads)
        self.assertNotEqual(self.client.objects[(OUT, 'testatlas/v2/layers/roads/roads.geojson')],
                            v1_roads)

    def test_rollback_leaves_version_prefixes_alone(self):
        self.publish('v1')
        self.publish('v2', edit='{"features": [1]}')
        before = {k: self.client.objects[(OUT, k)]
                  for k in self.keys('testatlas/v1/') + self.keys('testatlas/v2/')}
        versioning.set_current_version(self.config, version='v1', client=self.client)
        after = {k: self.client.objects[(OUT, k)]
                 for k in self.keys('testatlas/v1/') + self.keys('testatlas/v2/')}
        self.assertEqual(after, before)

    def test_a_failed_version_copy_leaves_the_previous_version_live(self):
        self.publish('v1')
        with mock.patch('atlas_store.serve_version_copy',
                        side_effect=RuntimeError('bucket unreachable')):
            with self.assertRaises(RuntimeError):
                self.publish('v2', edit='{"features": [1]}')
        pointer = atlas_store.get_json(OUT, 'testatlas/current.json', client=self.client)
        self.assertEqual(pointer['version'], 'v1')

    def test_an_atlas_with_no_public_outlets_still_publishes(self):
        # The version copy is empty,
        # which must not abort the publish before the pointer moves.
        self.config['assets']['webmap']['access'] = ['admin']
        result = self.publish('v1')
        self.assertEqual(result['version_copy']['status'], 'empty')
        self.assertEqual(result['version'], 'v1')
        self.assertEqual(self.keys('testatlas/v1/'), [])

    def test_a_reserved_version_name_is_refused_before_writing(self):
        for name in ('current', 'layers', 'catalog', 'jobs', 'tmp', 'a/b'):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    self.publish(name)
        # The test helper's staging write-back puts the staging catalog in OUT;
        # publish itself must have written nothing.
        written = [k for k in self.keys('testatlas/')
                   if not k.startswith('testatlas/catalog/staging')]
        self.assertEqual(written, [])


class TestVersionListAndRollback(unittest.TestCase):
    """What replaces `config['dataswale']['versions']` and the CURRENT symlink.

    The catalog is the index of what has been published, and `current.json` is
    the record of what is being served. Neither can be answered from a
    directory listing any more.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.client = FakeS3()
        self.addCleanup(self.tmp.cleanup)
        self.config = make_atlas(self.root)

    def publish(self, version, edit=None):
        if edit is not None:
            (self.root / 'testatlas' / 'staging' / 'layers' / 'roads' /
             'roads.geojson').write_text(edit)
        return publish_new_version(self.config, version=version, client=self.client)

    def keys(self, bucket, prefix=''):
        return sorted(k for (b, k) in self.client.objects
                      if b == bucket and k.startswith(prefix))

    def test_published_versions_come_back_newest_first(self):
        self.publish('v1')
        self.publish('v2', edit='{"features": [1]}')
        self.assertEqual(
            versioning.published_versions(self.config, client=self.client),
            ['v2', 'v1'])

    def test_an_unpublished_atlas_has_no_versions(self):
        self.assertEqual(
            versioning.published_versions(self.config, client=self.client), [])

    def test_current_version_reads_the_pointer(self):
        self.publish('v1')
        self.assertEqual(versioning.current_version(self.config, client=self.client),
                         'v1')

    def test_rollback_serves_the_previous_version(self):
        self.publish('v1')
        self.publish('v2', edit='{"features": [1]}')

        result = versioning.set_current_version(self.config, client=self.client)

        self.assertEqual(result['version'], 'v1')
        self.assertEqual(versioning.current_version(self.config, client=self.client),
                         'v1')
        mirrored = atlas_store.get_json(
            OUT, 'testatlas/current/layers/roads/roads.geojson', client=self.client)
        self.assertEqual(mirrored, {'features': []}, 'v1 bytes are being served')

    def test_rollback_needs_two_versions(self):
        self.publish('v1')
        with self.assertRaises(ValueError):
            versioning.set_current_version(self.config, client=self.client)

    def test_an_unknown_version_is_refused(self):
        self.publish('v1')
        with self.assertRaises(ValueError):
            versioning.set_current_version(self.config, version='nope',
                                           client=self.client)

    def test_rollback_can_name_a_version_explicitly(self):
        self.publish('v1')
        self.publish('v2', edit='{"features": [1]}')
        self.publish('v3', edit='{"features": [1, 2]}')

        versioning.set_current_version(self.config, version='v1', client=self.client)
        self.assertEqual(versioning.current_version(self.config, client=self.client),
                         'v1')

    def test_rollback_keeps_protected_outlets_out_of_the_public_bucket(self):
        """A rollback is a publish of an older version as far as the public
        bucket is concerned, so the tier filters apply here too (#177)."""
        self.publish('v1')
        self.publish('v2', edit='{"features": [1]}')
        versioning.set_current_version(self.config, client=self.client)

        served = self.keys(OUT, 'testatlas/current/')
        self.assertNotIn('testatlas/current/outlets/runbook/index.html', served)
        self.assertIn('testatlas/current/outlets/webmap/index.html', served)

    def test_rollback_copies_rather_than_re_uploads(self):
        """The bytes are already in S3; a rollback must not move them through
        this process."""
        self.publish('v1')
        self.publish('v2', edit='{"features": [1]}')
        before = len([c for c in self.client.calls if c[0] == 'upload_file'])

        versioning.set_current_version(self.config, client=self.client)

        after = len([c for c in self.client.calls if c[0] == 'upload_file'])
        self.assertEqual(after, before, 'no file uploads during a rollback')
        self.assertTrue(any(c[0] == 'copy_object' for c in self.client.calls))


class TestResetStaging(unittest.TestCase):
    """Reset staging to the served version, in the workspace.

    The session's write-back is what carries the result to S3, and the private
    bucket's own object versioning is what makes it recoverable — which is why
    the `staging-backup-{timestamp}` copytree is gone.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.client = FakeS3()
        self.addCleanup(self.tmp.cleanup)
        self.config = make_atlas(self.root)
        self.staging = self.root / 'testatlas' / 'staging'
        publish_new_version(self.config, version='v1', client=self.client)

    def reset(self):
        return versioning.reset_staging(self.config, client=self.client)

    def test_an_edited_layer_is_restored(self):
        roads = self.staging / 'layers' / 'roads' / 'roads.geojson'
        roads.write_text('{"features": ["EDITED"]}')

        self.reset()

        self.assertEqual(roads.read_text(), '{"features": []}')

    def test_a_layer_added_since_the_publish_is_removed(self):
        stray = self.staging / 'layers' / 'roads' / 'roads.tiff.jpg'
        stray.write_text('IMG')

        result = self.reset()

        self.assertFalse(stray.exists())
        self.assertIn('layers/roads/roads.tiff.jpg', result['removed'])

    def test_outlets_are_restored_from_the_archive(self):
        index = self.staging / 'outlets' / 'webmap' / 'index.html'
        index.write_text('STALE')

        self.reset()

        self.assertEqual(index.read_text(), 'webmap')

    def test_a_pending_delta_is_archived_not_left_to_reapply(self):
        """Left in place it would be re-applied by the next refresh, quietly
        undoing the reset. Deleted outright it would vanish from the only audit
        trail there is."""
        pending = (self.staging / 'deltas' / 'roads' /
                   'pending__1__create.geojson')
        self.assertTrue(pending.exists())

        result = self.reset()

        self.assertFalse(pending.exists())
        self.assertTrue((self.staging / 'deltas' / 'roads' / 'discarded' /
                         'pending__1__create.geojson').exists())
        self.assertEqual(result['discarded_deltas'],
                         ['deltas/roads/discarded/pending__1__create.geojson'])

    def test_the_applied_delta_archive_is_untouched(self):
        self.reset()
        self.assertTrue((self.staging / 'deltas' / 'roads' / 'work' /
                         'applied__0__create.geojson').exists())

    def test_the_discard_directory_is_never_hydrated_back(self):
        """`discarded/` is an archive path, so the next session does not
        download it and a run cannot re-apply it."""
        self.reset()
        self.assertTrue(atlas_workspace.is_archive_path(
            'deltas/roads/discarded/pending__1__create.geojson'))

    def test_an_unpublished_atlas_cannot_be_reset(self):
        fresh = dict(self.config, name='never_published')
        with self.assertRaises(ValueError):
            versioning.reset_staging(fresh, client=self.client)


if __name__ == '__main__':
    unittest.main()


class TestPublishFromTheStagingCatalog(unittest.TestCase):
    """Publish promotes the staging catalog: nothing hydrated, bytes copied in S3."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.client = FakeS3()

    def test_layers_and_outlets_are_copied_server_side_not_uploaded(self):
        config = make_atlas(self.root)
        uploads = []
        orig = self.client.upload_file
        self.client.upload_file = lambda *a, **k: (uploads.append(a), orig(*a, **k))
        # delete the local staging after the helper syncs it: publish must not need it
        staging = self.root / 'testatlas' / 'staging'
        real = versioning.publish_new_version

        def publish_without_local(config, version, client, **kw):
            shutil.rmtree(staging)
            return real(config, version, client=client, **kw)
        with mock.patch.object(versioning, 'publish_new_version', publish_without_local):
            result = publish_new_version(config, version='v1', client=self.client)
        self.assertEqual(result['catalog']['written_layers'], ['roads'])
        self.assertIn('webmap', result['catalog']['written_outlets'])
        self.assertTrue(any(k.startswith('testatlas/current/outlets/webmap/')
                            for (b, k) in self.client.objects if b == OUT))
        # only #135 stubs may be uploaded; real content is copied
        self.assertEqual([a for a in uploads if 'stub' not in str(a[0])], [])

    def test_an_empty_staging_catalog_is_refused(self):
        config = make_atlas(self.root)
        with self.assertRaisesRegex(ValueError, 'staging catalog is empty'):
            versioning.publish_new_version(config, version='v1', client=self.client)
        self.assertEqual([k for (b, k) in self.client.objects], [])
