"""The use_photo job: a reviewed photo becomes a feature, exactly once."""
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

import atlas_job_runners as runners
import atlas_jobs
import atlas_lock
import atlas_store
import ingest_queue as iq
from fake_s3 import FakeS3
from photo_fixtures import jpeg
from test_ingest_queue import CONFIG

B = 'priv'


class UsePhotoJob(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.layers = Path(tmp.name)
        self.s3, self.deltas, self.fail = FakeS3(), [], None
        self.config = json.loads(json.dumps(CONFIG))

        # Stand-ins for the layer code, over a real file: other test modules
        # leave mocks of it in sys.modules, so the real one can't be relied on.
        def path(config, layer):
            return self.layers / f'{layer}.geojson'

        def write_delta(config, layer, fc, action, source):
            if self.fail:
                raise self.fail
            self.deltas.append((layer, action, source, fc))

        def refresh(config, layer):
            path(config, layer).write_text(json.dumps(self.deltas[-1][3]))

        swale = SimpleNamespace(
            layer_as_path=path, refresh_vector_layer=refresh,
            layer_as_featurecollection=lambda c, l: json.loads(path(c, l).read_text()))

        @contextmanager
        def session(job, inputs=None, wanted=None):
            self.inputs = inputs(self.config)
            yield SimpleNamespace(config=self.config)

        self.session = session
        for p in (patch.dict(sys.modules, {'dataswale_geojson': swale,
                                           'deltas_geojson': SimpleNamespace(write_delta=write_delta)}),
                  patch.object(runners, '_session', lambda *a, **k: self.session(*a, **k)),
                  patch.object(atlas_store, '_s3', lambda *a: self.s3),
                  patch.object(atlas_store, 'cloud_settings', lambda c: {'private_bucket': B}),
                  patch.dict(os.environ, {'ATLAS_DATA_BUCKET': 'pub'})):
            p.start()
            self.addCleanup(p.stop)

        self.item = iq.add(self.s3, B, 'scvfd', iq.EMAIL, jpeg(40.0, -124.0), 'a.jpg',
                           '2026-12-20T18:00:00+00:00', sender='crew@example.org', subject='Gate')
        params = iq.claim(self.s3, B, CONFIG, self.item['id'], 'chief')
        self.job = atlas_jobs.new_job('scvfd', 'use_photo', **params)

    def run_job(self):
        return runners.RUNNERS['use_photo'](self.job, lambda message: None)

    def public(self):
        return [k for b, k in self.s3.objects if b == 'pub']

    def test_the_photo_is_added_and_leaves_the_queue(self):
        self.assertEqual(self.public(), [])          # private until used
        self.run_job()
        layer, action, source, fc = self.deltas[0]
        self.assertEqual((layer, action, source), ('photos', 'create', 'email_photo'))
        self.assertEqual(len(self.public()), 1)
        self.assertTrue(fc['features'][0]['properties']['image_url'].endswith(self.public()[0]))
        self.assertEqual(iq.count(self.s3, B, 'scvfd'), 0)
        used = json.loads(self.s3.objects[(B, iq.item_key('scvfd', 'used', self.item['id']))]['body'])
        self.assertEqual(used['used']['by'], 'chief')

    def test_only_its_layer_is_hydrated(self):
        self.run_job()
        self.assertIn('layers/photos/', self.inputs)
        self.assertNotIn('layers/hydrants/', self.inputs)

    def test_a_rerun_after_the_layer_was_written_adds_nothing(self):
        with patch.object(iq, 'finish', side_effect=RuntimeError('died')):
            with self.assertRaises(RuntimeError):
                self.run_job()
        self.run_job()
        self.assertIn('already added', self.run_job())
        self.assertEqual((len(self.deltas), iq.count(self.s3, B, 'scvfd')), (1, 0))

    def test_a_failure_puts_the_photo_back_with_the_reason(self):
        self.fail = ValueError('disk full')
        with self.assertRaises(ValueError):
            self.run_job()
        row = iq.listing(self.s3, B, CONFIG)['items'][0]
        self.assertEqual((row['adding'], row['error']), (False, 'Not added: disk full'))

    def test_a_busy_atlas_keeps_the_claim_for_the_retry(self):
        class Busy(atlas_lock.AtlasLocked):
            def __init__(self):
                pass

        def busy(*a, **k):
            raise Busy()
        self.session = busy
        with self.assertRaises(atlas_lock.AtlasLocked):
            self.run_job()
        self.assertTrue(iq.listing(self.s3, B, CONFIG)['items'][0]['adding'])

    def test_runs_on_lambda(self):
        self.assertEqual(atlas_jobs.route(CONFIG, self.job), 'lambda')


if __name__ == '__main__':
    unittest.main()
