"""The photo ingest routes, on an app holding just their router (webapp itself
needs Python 3.10+)."""
import base64
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

pytest.importorskip('fastapi')
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import atlas_auth  # noqa: E402
import webapp_auth  # noqa: E402
import webapp_ingest  # noqa: E402
from fake_s3 import FakeS3  # noqa: E402
from photo_fixtures import jpeg  # noqa: E402
from test_ingest_queue import CONFIG  # noqa: E402


class IngestRoutes(unittest.TestCase):
    def setUp(self):
        self.s3, self.ses = FakeS3(), MagicMock()
        for p in (patch.object(webapp_ingest, 'clients', lambda: (self.s3, 'priv')),
                  patch.object(webapp_ingest, 'ses_client', lambda: self.ses),
                  patch.object(webapp_ingest, 'atlas_config', lambda atlas, purpose: CONFIG)):
            p.start()
            self.addCleanup(p.stop)
        app = FastAPI()
        app.include_router(webapp_ingest.router)
        app.add_exception_handler(webapp_auth.AuthRequired,
                                  lambda request, exc: webapp_auth.auth_required_response(exc, request))
        self.client = TestClient(app)

    def email(self, image=None, **kw):
        return self.client.post('/ingest/email_photo', json={
            'subject': 'Gate', 'sender': 'crew@example.org', 'atlas_name': 'scvfd',
            'image_data': base64.b64encode(image or jpeg(40.0, -124.0)).decode(),
            'filename': 'a.jpg', 'received_at': '2026-12-20T18:00:00+00:00', **kw})

    def web(self, **kw):
        return self.client.post('/ingest/web_photo', json={
            'atlas_name': 'scvfd', 'layer_name': 'photos', 'filename': 'a.jpg',
            'image_data': base64.b64encode(jpeg()).decode(), **kw})

    def test_an_email_without_gps_is_accepted(self):
        # A 200 is what lets the Lambda delete the raw email.
        response = self.email(jpeg())
        self.assertEqual((response.status_code, response.json()['status']), (200, 'ok'))
        self.assertEqual(self.client.get('/ingest/queue/scvfd/count').json(), {'count': 1})

    def test_no_body_text(self):
        self.assertEqual(self.email(body_text=None).status_code, 200)
        self.assertEqual(self.client.get('/ingest/queue/scvfd').json()['items'][0]['layer'], 'photos')

    def test_a_web_upload_joins_the_same_queue(self):
        self.email()
        self.assertEqual(self.web(fallback_lat=40.1, fallback_lon=-124.1).status_code, 200)
        items = self.client.get('/ingest/queue/scvfd').json()['items']
        self.assertEqual(sorted(i['via'] for i in items), ['email', 'web'])
        self.assertEqual(self.web(layer_name='roads').status_code, 400)

    def test_a_web_upload_needs_a_member(self):
        with patch.dict(os.environ, {'ATLAS_AUTH': 'on'}):
            self.assertEqual(self.web().status_code, 401)
        self.assertEqual(self.s3.objects, {})

    def test_the_image_link(self):
        item = self.email().json()['id']
        self.assertIn('/pending/', self.client.get(f'/ingest/queue/scvfd/{item}/image').json()['url'])
        self.assertEqual(self.client.get('/ingest/queue/scvfd/nope/image').status_code, 404)

    def test_discard_and_email(self):
        a, b = self.email().json()['id'], self.email().json()['id']
        self.assertEqual(self.client.post(f'/ingest/queue/scvfd/{a}/discard').json()['count'], 1)
        sent = self.client.post(f'/ingest/queue/scvfd/{b}/email', json={'subject': 's', 'body': 'b'})
        self.assertEqual(sent.json(), {'status': 'ok', 'sent_to': 'crew@example.org', 'count': 0})
        self.assertEqual(self.client.post(f'/ingest/queue/scvfd/{b}/discard').status_code, 404)

    def test_the_queue_is_admin_only(self):
        for route in webapp_ingest.router.routes:
            if '/queue/' in route.path:
                self.assertEqual(atlas_auth.required_role(route.path), atlas_auth.ADMIN, route.path)
        self.assertEqual(atlas_auth.required_role('/ingest/queue/{swalename}/{item}/use'),
                         atlas_auth.ADMIN)


if __name__ == '__main__':
    unittest.main()
