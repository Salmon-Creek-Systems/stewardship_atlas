"""superadmin.list_atlases: every atlas in the deployment (import-light), and
the /superadmin routes (server env: imports webapp)."""
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

import superadmin  # noqa: E402
from fake_s3 import FakeS3  # noqa: E402

PRIV, OUT = 'privb', 'outb'


def seed(s3):
    s3.put_object(Bucket=PRIV, Key='kennedy/staging/atlas.geojson', Body=b'{}')
    s3.put_object(Bucket=PRIV, Key='zz_scratch/staging/atlas.geojson', Body=b'{}')
    s3.put_object(Bucket=PRIV, Key='abi_demo/staging/atlas.geojson', Body=b'{}')
    # Not atlases: no staging source.
    s3.put_object(Bucket=PRIV, Key='_people/invites.json', Body=b'{}')
    s3.put_object(Bucket=PRIV, Key='usage/index.html', Body=b'x')
    s3.put_object(Bucket=PRIV, Key='shared/thing.json', Body=b'{}')
    s3.put_object(Bucket=OUT, Key='kennedy/current.json', Body=json.dumps(
        {'atlas': 'kennedy', 'version': 'v20261201', 'published_at': '2026-12-01T10:00:00'}))


class TestListAtlases(unittest.TestCase):
    def test_only_prefixes_with_a_staging_source(self):
        s3 = FakeS3()
        seed(s3)
        rows = superadmin.list_atlases(s3, PRIV, OUT)
        # Active atlases first, then by name.
        self.assertEqual([r['name'] for r in rows], ['abi_demo', 'kennedy', 'zz_scratch'])
        self.assertEqual([r['active'] for r in rows], [True, True, False])

    def test_published_version_from_the_pointer(self):
        s3 = FakeS3()
        seed(s3)
        rows = {r['name']: r for r in superadmin.list_atlases(s3, PRIV, OUT)}
        self.assertEqual(rows['kennedy']['current_version'], 'v20261201')
        self.assertEqual(rows['kennedy']['published_at'], '2026-12-01T10:00:00')
        self.assertIsNone(rows['abi_demo']['current_version'])
        self.assertEqual(rows['kennedy']['links']['admin_console'],
                         '/kennedy/staging/outlets/console/admin/')
        self.assertEqual(rows['kennedy']['links']['public_console'],
                         '/kennedy/current/outlets/console/public/')

    def test_empty_bucket(self):
        self.assertEqual(superadmin.list_atlases(FakeS3(), PRIV, OUT), [])


class TestLoginPageForBrowsers(unittest.TestCase):
    """A browser opening /superadmin without a login gets the login page."""

    def setUp(self):
        pytest.importorskip("fastapi")
        import webapp_auth
        self.webapp_auth = webapp_auth

    def request(self, path, accept='text/html,application/xhtml+xml', method='GET'):
        return SimpleNamespace(method=method, url=SimpleNamespace(path=path),
                               headers={'accept': accept})

    def wants(self, request, error='login_required'):
        exc = self.webapp_auth.AuthRequired({'error': error})
        return self.webapp_auth.wants_login_page(request, exc)

    def test_browser_navigation_to_a_page(self):
        for path in ('/superadmin', '/usage', '/usage/report.html'):
            self.assertTrue(self.wants(self.request(path)), path)
        self.assertTrue(self.wants(self.request('/superadmin'), 'forbidden'))

    def test_data_and_other_refusals_stay_json(self):
        self.assertFalse(self.wants(self.request('/superadmin/atlases', accept='*/*')))
        self.assertFalse(self.wants(self.request('/delta_upload/kennedy')))
        self.assertFalse(self.wants(self.request('/superadmin', method='POST')))
        self.assertFalse(self.wants(self.request('/superadmin'), 'not_via_cloudfront'))
        self.assertFalse(self.wants(None))

    def test_login_page_is_there(self):
        self.assertTrue(self.webapp_auth.LOGIN_PAGE.is_file())


class TestSuperadminRoutes(unittest.TestCase):
    def setUp(self):
        pytest.importorskip("fastapi")
        from fastapi.testclient import TestClient
        os.environ.setdefault("SWALES_ROOT", "/fake/swales")
        import webapp
        self.webapp = webapp
        self.s3 = FakeS3()
        seed(self.s3)
        for p in (patch('atlas_store._s3', lambda: self.s3),
                  patch.dict(os.environ, {'ATLAS_PRIVATE_BUCKET': PRIV,
                                          'ATLAS_OUTLETS_BUCKET': OUT})):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(webapp.app, raise_server_exceptions=False)

    def test_atlases(self):
        r = self.client.get('/superadmin/atlases')
        self.assertEqual(r.status_code, 200)
        self.assertEqual([a['name'] for a in r.json()['atlases']],
                         ['abi_demo', 'kennedy', 'zz_scratch'])

    def test_page(self):
        r = self.client.get('/superadmin')
        self.assertEqual(r.status_code, 200)
        self.assertIn('/api/superadmin/atlases', r.text)
        self.assertEqual(r.headers['cache-control'], 'no-store')
        # Generate Atlas Creation Link posts to the scs-admin invite route.
        self.assertIn('Generate Atlas Creation Link', r.text)
        self.assertIn("'/api/onboarding/invites'", r.text)
        paths = {getattr(rt, 'path', None) for rt in self.webapp.app.routes}
        self.assertIn('/onboarding/invites', paths)

    def test_no_trailing_slash_route(self):
        paths = {getattr(r, 'path', None) for r in self.webapp.app.routes}
        self.assertIn('/superadmin', paths)
        self.assertNotIn('/superadmin/', paths)

    def test_only_scs_admin(self):
        import atlas_auth
        for path in ('/superadmin', '/superadmin/atlases'):
            required = atlas_auth.required_role(path)
            self.assertIsNone(atlas_auth.authorize(required, None, [atlas_auth.SCS_ADMIN_GROUP]))
            self.assertIsNotNone(atlas_auth.authorize(required, None, ['kennedy-admin']))
            self.assertIsNotNone(atlas_auth.authorize(required, None, None))
