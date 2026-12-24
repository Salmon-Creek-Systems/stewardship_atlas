"""The job endpoints: /refresh_layer, /materialize_asset, /publish, /refresh
(box assets), and /job-status. Requires fastapi (server env).

The config session and the queue clients are faked; what is checked is that a
request becomes the right job, on the right queue, with a status to poll.
"""
import json
import os
import sys
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

os.environ.setdefault("SWALES_ROOT", "/fake/swales")
import webapp  # noqa: E402
from fake_s3 import FakeS3  # noqa: E402

CONFIG = {
    "name": "testatlas",
    "dataswale": {"layers": [{"name": "roads", "geometry_type": "linestring"},
                             {"name": "dem", "geometry_type": "raster"}]},
    "assets": {
        "webmap": {"type": "outlet", "config": {"fetch_type": "webmap"}},
        "runbook": {"type": "outlet", "config": {"fetch_type": "runbook", "runs_on": "box"}},
        "dem": {"type": "inlet", "config": {"out_layer": "dem", "runs_on": "box"}},
    },
}
URLS = {'lambda': 'q-jobs', 'box': 'q-render'}


class FakeSqs:
    def __init__(self):
        self.sent = []

    def send_message(self, QueueUrl, MessageBody):
        self.sent.append((QueueUrl, json.loads(MessageBody)))


class JobEndpointTest(unittest.TestCase):
    def setUp(self):
        self.s3, self.sqs = FakeS3(), FakeSqs()

        @contextmanager
        def config_session(swale, purpose):
            yield SimpleNamespace(config=json.loads(json.dumps(CONFIG)))

        for p in (patch.object(webapp, '_config_session', config_session),
                  patch.object(webapp, '_job_clients',
                               lambda: (self.s3, self.sqs, 'privb', URLS))):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(webapp.app, raise_server_exceptions=False)

    def queue_of(self, resp):
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body['status'], 'started')
        [(url, msg)] = self.sqs.sent
        self.assertEqual(msg, {'atlas': 'testatlas', 'id': body['job_id']})
        return url, body

    def status(self, job_id):
        return self.client.get(f"/job-status?swale=testatlas&id={job_id}").json()


class TestRefreshLayer(JobEndpointTest):
    def test_a_cascade_goes_to_the_box(self):
        url, body = self.queue_of(self.client.get("/refresh_layer?swale=testatlas&layer=roads"))
        self.assertEqual(url, 'q-render')
        job = self.status(body['job_id'])
        self.assertEqual(job['state'], 'queued')
        self.assertEqual(job['params'], {'layer': 'roads', 'mode': 'update', 'cascade': True})

    def test_a_plain_update_runs_on_lambda(self):
        url, _ = self.queue_of(self.client.get(
            "/refresh_layer?swale=testatlas&layer=roads&cascade=false"))
        self.assertEqual(url, 'q-jobs')

    def test_rebuilding_a_heavy_inlets_layer_goes_to_the_box(self):
        url, _ = self.queue_of(self.client.get(
            "/refresh_layer?swale=testatlas&layer=dem&mode=rebuild&cascade=false"))
        self.assertEqual(url, 'q-render')

    def test_bad_requests_queue_nothing(self):
        self.assertEqual(self.client.get(
            "/refresh_layer?swale=testatlas&layer=roads&mode=sideways").status_code, 400)
        self.assertEqual(self.client.get(
            "/refresh_layer?swale=testatlas&layer=nope").status_code, 400)
        self.assertEqual(self.sqs.sent, [])


class TestMaterializeAndRefresh(JobEndpointTest):
    def test_materialize_routes_by_runs_on(self):
        url, _ = self.queue_of(self.client.get("/materialize_asset?swale=testatlas&asset=runbook"))
        self.assertEqual(url, 'q-render')

    def test_unknown_asset(self):
        self.assertEqual(self.client.get(
            "/materialize_asset?swale=testatlas&asset=nope").status_code, 400)

    def test_refresh_of_a_box_asset_is_queued(self):
        url, body = self.queue_of(self.client.get("/refresh?swale=testatlas&asset=runbook"))
        self.assertEqual((url, body['target']), ('q-render', 'box'))


class TestLayerChanges(JobEndpointTest):
    def test_refresh_of_a_light_asset_is_a_lambda_job_too(self):
        url, body = self.queue_of(self.client.get("/refresh?swale=testatlas&asset=webmap"))
        self.assertEqual((url, body['target']), ('q-jobs', 'lambda'))

    def test_edit_layer_queues_its_changes(self):
        url, body = self.queue_of(self.client.post("/edit_layer/testatlas/roads",
                                                   json={'color': '#ff0000'}))
        self.assertEqual(url, 'q-jobs')
        self.assertEqual(self.status(body['job_id'])['params'],
                         {'layer': 'roads', 'changes': {'color': '#ff0000'}})

    def test_edit_of_an_unknown_layer_is_refused(self):
        self.assertEqual(self.client.post("/edit_layer/testatlas/nope", json={}).status_code, 400)
        self.assertEqual(self.sqs.sent, [])

    def test_add_an_empty_layer(self):
        url, body = self.queue_of(self.client.post(
            "/add_layer/testatlas/hydrants", json={'geometry': 'point', 'source': 'empty'}))
        params = self.status(body['job_id'])['params']
        self.assertEqual((params['layer'], params['source'], params['s3_key']),
                         ('hydrants', 'empty', None))

    def test_delete_needs_the_name_typed_back(self):
        plan = {'blockers': [], 'assets_removed': []}
        with patch('atlas.delete_layer', return_value=plan) as dl:
            self.assertEqual(self.client.post("/delete_layer/testatlas/roads",
                                              json={'confirm': 'nope'}).status_code, 400)
            self.assertEqual(self.client.post("/delete_layer/testatlas/roads",
                                              json={'dry_run': True}).json()['plan'], plan)
            self.assertEqual(self.sqs.sent, [])
            url, _ = self.queue_of(self.client.post("/delete_layer/testatlas/roads",
                                                    json={'confirm': 'roads'}))
        self.assertEqual(url, 'q-jobs')
        self.assertTrue(all(c.kwargs.get('dry_run') for c in dl.call_args_list))

    def test_a_blocked_delete_queues_nothing(self):
        with patch('atlas.delete_layer', return_value={'blockers': ['used by runbook']}):
            self.assertEqual(self.client.post("/delete_layer/testatlas/roads",
                                              json={'confirm': 'roads'}).status_code, 400)
        self.assertEqual(self.sqs.sent, [])


class TestPublishAndStatus(JobEndpointTest):
    def test_publish_is_a_lambda_job(self):
        url, body = self.queue_of(self.client.get("/publish?swale=testatlas"))
        self.assertEqual(url, 'q-jobs')
        self.assertTrue(body['publishing'])
        self.assertEqual(self.status(body['job_id'])['kind'], 'publish')

    def test_unknown_job(self):
        self.assertEqual(self.client.get("/job-status?swale=testatlas&id=nope").status_code, 404)


class TestRefreshConsole(JobEndpointTest):
    """Superadmin's Refresh: one lambda job that rebuilds the console and publishes."""

    def setUp(self):
        super().setUp()
        p = patch('atlas_store._s3', lambda: self.s3)
        p.start()
        self.addCleanup(p.stop)

    def test_refresh_is_a_lambda_job(self):
        url, body = self.queue_of(self.client.post('/superadmin/atlases/testatlas/refresh'))
        self.assertEqual(url, 'q-jobs')
        self.assertEqual(self.status(body['job_id'])['kind'], 'refresh_console')

    def test_a_deleted_atlas_is_refused(self):
        self.s3.put_object(Bucket='privb', Key='testatlas/deleted.json', Body=b'{"deleted_at": "x"}')
        with patch.dict(os.environ, {'ATLAS_PRIVATE_BUCKET': 'privb'}):
            r = self.client.post('/superadmin/atlases/testatlas/refresh')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.sqs.sent, [])

    def test_the_runner_rebuilds_the_console_then_publishes(self):
        from contextlib import contextmanager
        from types import SimpleNamespace
        import atlas_job_runners
        calls, lines = [], []

        @contextmanager
        def session(job, **kw):
            calls.append('session')
            yield SimpleNamespace(config={'name': 'testatlas', 'assets': {'console': {}}})
        with patch('atlas_job_runners._session', session), \
                patch('atlas.materialize', lambda c, name: calls.append(f'materialize {name}')), \
                patch('versioning.publish_new_version', lambda c: calls.append('publish') or {'version': 'v9'}):
            result = atlas_job_runners.run_refresh_console(
                {'id': 'j', 'atlas': 'testatlas', 'kind': 'refresh_console', 'params': {}}, lines.append)
        # Two sessions: publish promotes what the first one wrote back.
        self.assertEqual(calls, ['session', 'materialize console', 'session', 'publish'])
        self.assertIn('v9', result)
        self.assertEqual(lines[-1], 'Published version v9')


class TestCreateAtlas(JobEndpointTest):
    """POST /create_atlas becomes a create_atlas job on the box queue."""
    BBOX = {"west": -124.0, "east": -123.8, "south": 40.16, "north": 40.26}

    def setUp(self):
        super().setUp()
        for p in (patch('atlas_workspace.is_seeded', lambda *a: False),
                  patch('atlas_store._s3', lambda: self.s3)):
            p.start()
            self.addCleanup(p.stop)

    def post(self, **body):
        return self.client.post("/create_atlas", json={"name": "New Atlas", "slug": "newatlas",
                                                       "starter": "simple", **body})

    def started(self, resp):
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        [(url, msg)] = self.sqs.sent
        self.assertEqual(url, 'q-render')
        self.assertEqual(msg, {'atlas': 'newatlas', 'id': body['job_id']})
        return body, self.client.get(f"/job-status?swale=newatlas&id={body['job_id']}").json()

    def test_a_bbox_create_is_queued_for_the_box(self):
        body, job = self.started(self.post(bbox=self.BBOX))
        self.assertEqual(job['kind'], 'create_atlas')
        self.assertEqual(job['state'], 'queued')
        self.assertEqual(job['params']['bbox'], self.BBOX)
        self.assertEqual(job['params']['starter'], 'simple')
        self.assertGreater(body['expected_steps'], 5)
        self.assertNotIn('boundary_key', job['params'])

    def test_an_upload_is_stored_beside_the_job_not_in_it(self):
        boundary = {"type": "FeatureCollection", "features": [{
            "type": "Feature", "properties": {},
            "geometry": {"type": "Polygon", "coordinates": [[
                [-124.0, 40.16], [-123.8, 40.16], [-123.8, 40.26], [-124.0, 40.16]]]}}]}
        body, job = self.started(self.post(boundary=boundary))
        key = job['params']['boundary_key']
        self.assertEqual(key, f"newatlas/jobs/{body['job_id']}.boundary.geojson")
        self.assertEqual(json.loads(self.s3.objects[('privb', key)]['body']), boundary)
        self.assertNotIn('boundary', job['params'])

    def test_email_is_not_registered_off_prod_or_without_a_login(self):
        _body, job = self.started(self.post(bbox=self.BBOX))
        self.assertFalse(job['params']['register_email'])
        self.assertIsNone(job['requested_by'])

    def test_a_taken_name_is_refused_without_a_job(self):
        with patch('atlas_workspace.is_seeded', lambda *a: True):
            resp = self.post(bbox=self.BBOX)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(self.sqs.sent, [])

    def test_an_unknown_starter_is_a_400(self):
        resp = self.post(bbox=self.BBOX, starter="no_such_starter")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.sqs.sent, [])


class TestRenderWorkerWake(TestCreateAtlas):
    """A box job starts the Fargate worker, which sits at zero tasks (#268).

    /create_atlas queued its job without a wake, so every create on prod sat
    in 'queued' until someone started the worker by hand (sfm, 2026-12-09).
    """

    def setUp(self):
        super().setUp()
        self.wakes = []
        p = patch.object(webapp, '_wake_render_worker', lambda: self.wakes.append(1))
        p.start()
        self.addCleanup(p.stop)

    def test_a_create_wakes_the_worker(self):
        self.started(self.post(bbox=self.BBOX))
        self.assertEqual(len(self.wakes), 1)

    def test_a_box_job_wakes_the_worker(self):
        url, _body = self.queue_of(self.client.get("/refresh_layer?swale=testatlas&layer=roads"))
        self.assertEqual(url, 'q-render')
        self.assertEqual(len(self.wakes), 1)

    def test_a_lambda_job_does_not(self):
        url, _body = self.queue_of(self.client.get("/materialize_asset?swale=testatlas&asset=webmap"))
        self.assertEqual(url, 'q-jobs')
        self.assertEqual(self.wakes, [])

    def test_only_the_helper_queues_jobs(self):
        """A new direct atlas_jobs.submit( call would skip the wake."""
        source = open(webapp.__file__).read()
        self.assertEqual(source.count('atlas_jobs.submit('), 1,
                         "queue jobs through webapp._submit, which wakes the render worker")


class UseQueuedPhotoTest(JobEndpointTest):
    """/ingest/queue/{atlas}/{item}/use claims the photo and queues a job."""

    def setUp(self):
        super().setUp()
        import ingest_queue
        import webapp_ingest
        from photo_fixtures import jpeg
        config = json.loads(json.dumps(CONFIG))
        config['dataswale'] = {'bbox': {'north': 41, 'south': 39, 'east': -123, 'west': -125},
                               'layers': [{'name': 'photos', 'geometry_type': 'point'}]}
        config['email_photo_default_layer'] = 'photos'

        @contextmanager
        def config_session(swale, purpose):
            yield SimpleNamespace(config=config)

        for p in (patch.object(webapp, '_config_session', config_session),
                  patch.object(webapp_ingest, 'clients', lambda: (self.s3, 'privb'))):
            p.start()
            self.addCleanup(p.stop)
        self.queue = ingest_queue
        self.item = ingest_queue.add(self.s3, 'privb', 'testatlas', 'email', jpeg(40.0, -124.0),
                                     'a.jpg', '2026-12-20T18:00:00+00:00', subject='Gate')
        self.http = TestClient(webapp.app)

    def use(self, **body):
        return self.http.post(f"/ingest/queue/testatlas/{self.item['id']}/use", json=body)

    def test_use_queues_one_job_with_the_admins_changes(self):
        response = self.use(title='New')
        self.assertEqual(response.status_code, 200, response.text)
        [(queue, message)] = self.sqs.sent
        self.assertEqual(queue, 'q-jobs')
        params = webapp.atlas_jobs.read_status(self.s3, 'privb', 'testatlas', message['id'])['params']
        self.assertEqual((params['title'], params['layer'], params['lat']), ('New', 'photos', 40.0))
        self.assertEqual(self.use().status_code, 409)      # a double-click
        self.assertEqual(len(self.sqs.sent), 1)

    def test_a_job_that_cannot_be_queued_releases_the_photo(self):
        with patch.object(webapp, 'submit_job', side_effect=RuntimeError('no queue')):
            with self.assertRaises(RuntimeError):
                self.use()
        self.assertIsNone(self.queue.get(self.s3, 'privb', 'testatlas', self.item['id'])['claim'])


if __name__ == '__main__':
    unittest.main()
