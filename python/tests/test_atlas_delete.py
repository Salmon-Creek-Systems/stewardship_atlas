"""Deleting a whole atlas from the superadmin page (atlas_delete.py)."""
import json
import os
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

import atlas_auth  # noqa: E402
import atlas_delete  # noqa: E402
from fake_s3 import FakeS3  # noqa: E402

PRIV, OUT = 'privb', 'outb'
SETTINGS = {'private_bucket': PRIV, 'outlets_bucket': OUT,
            'public_base_url': 'https://example.org', 'distribution_id': ''}


def seed(s3, n_layers=3):
    for atlas in ('zz_scratch', 'zz_scratch2', 'kennedy'):
        s3.put_object(Bucket=PRIV, Key=f'{atlas}/staging/atlas.geojson', Body=b'{}')
        for i in range(n_layers):
            s3.put_object(Bucket=PRIV, Key=f'{atlas}/staging/layers/l{i}/l{i}.geojson', Body=b'{}')
        s3.put_object(Bucket=OUT, Key=f'{atlas}/current.json', Body=b'{}')
        s3.put_object(Bucket=OUT, Key=f'{atlas}/current/outlets/webmap/index.html', Body=b'x')
        s3.put_object(Bucket=OUT, Key=f'{atlas}/catalog/catalog.json', Body=json.dumps(
            {'type': 'Catalog', 'id': atlas, 'links': []}))
    s3.put_object(Bucket=PRIV, Key='_people/invites.json', Body=json.dumps({'invites': {
        'a@example.org': {'zz_scratch': {'role': 'admin'}, 'zz_scratch2': {'role': 'internal'}},
        'b@example.org': {'zz_scratch': {'role': 'admin'}}}}))


def keys(s3, bucket, prefix):
    return [k for (b, k) in s3.objects if b == bucket and k.startswith(prefix)]


class TestDelete(unittest.TestCase):
    def setUp(self):
        self.s3 = FakeS3()
        seed(self.s3)

    def delete(self, name, **kw):
        return atlas_delete.delete_atlas(name, self.s3, settings=SETTINGS, **kw)

    def test_deletes_both_trees_and_nothing_else(self):
        result = self.delete('zz_scratch')
        self.assertTrue(result['done'])
        self.assertEqual(keys(self.s3, PRIV, 'zz_scratch/'), [])
        self.assertEqual(keys(self.s3, OUT, 'zz_scratch/'), [])
        # A name that merely starts the same, and other atlases, are untouched.
        self.assertTrue(keys(self.s3, PRIV, 'zz_scratch2/'))
        self.assertTrue(keys(self.s3, OUT, 'zz_scratch2/'))
        self.assertTrue(keys(self.s3, PRIV, 'kennedy/'))
        self.assertEqual(result['deleted'], {OUT: 3, PRIV: 4})

    def test_site_catalog_rebuilt_without_it_and_invites_dropped(self):
        result = self.delete('zz_scratch')
        site = json.loads(self.s3.get_object(Bucket=OUT, Key='catalog/catalog.json')['Body'].read())
        hrefs = json.dumps(site.get('links', []))
        self.assertNotIn('zz_scratch/', hrefs)
        self.assertIn('zz_scratch2/', hrefs)
        self.assertEqual(result['site_catalog'], 'rebuilt')
        invites = json.loads(self.s3.get_object(Bucket=PRIV, Key='_people/invites.json')['Body'].read())
        self.assertEqual(invites['invites'], {'a@example.org': {'zz_scratch2': {'role': 'internal'}}})
        self.assertEqual(result['people_invites_removed'], 2)
        self.assertEqual(result['invalidation'], 'skipped')

    def test_refusals(self):
        for name, status in (('kennedy', 409), ('9bad', 400), ('../x', 400), ('', 400),
                             ('shared', 400), ('nope', 404)):
            with self.assertRaises(atlas_delete.DeleteError, msg=name) as e:
                self.delete(name)
            self.assertEqual(e.exception.status, status, name)
        self.assertTrue(keys(self.s3, PRIV, 'kennedy/'))

    def test_a_held_lease_refuses_and_an_expired_one_does_not(self):
        lock = {'owner': 'worker', 'purpose': 'publish', 'expires_at': time.time() + 600}
        self.s3.put_object(Bucket=PRIV, Key='zz_scratch/lock', Body=json.dumps(lock))
        with self.assertRaises(atlas_delete.DeleteError) as e:
            self.delete('zz_scratch')
        self.assertEqual(e.exception.status, 409)
        self.assertIn('publish', str(e.exception))
        lock['expires_at'] = time.time() - 1
        self.s3.put_object(Bucket=PRIV, Key='zz_scratch/lock', Body=json.dumps(lock))
        self.assertTrue(self.delete('zz_scratch')['done'])

    def test_a_large_atlas_takes_several_calls(self):
        self.s3 = FakeS3(page_size=2)
        seed(self.s3, n_layers=6)
        ticks = iter(range(1000))
        clock = lambda: next(ticks) * 100.0  # every call is past the deadline   # noqa: E731
        calls, result = 0, {'done': False}
        while not result['done']:
            result = self.delete('zz_scratch', budget_s=1, clock=clock)
            calls += 1
            self.assertLess(calls, 20)
        self.assertGreater(calls, 2)
        self.assertEqual(keys(self.s3, PRIV, 'zz_scratch/'), [])
        self.assertEqual(keys(self.s3, OUT, 'zz_scratch/'), [])


class TestRoute(unittest.TestCase):
    def setUp(self):
        import pytest
        pytest.importorskip('fastapi')
        from fastapi.testclient import TestClient
        os.environ.setdefault('SWALES_ROOT', '/fake/swales')
        import webapp
        self.webapp = webapp
        self.s3 = FakeS3()
        seed(self.s3)
        for p in (patch('atlas_store._s3', lambda: self.s3),
                  patch.dict(os.environ, {'ATLAS_PRIVATE_BUCKET': PRIV, 'ATLAS_OUTLETS_BUCKET': OUT,
                                          'ATLAS_DISTRIBUTION_ID': ''})):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(webapp.app, raise_server_exceptions=False)

    def test_confirm_must_repeat_the_name(self):
        r = self.client.post('/superadmin/atlases/zz_scratch/delete', json={'confirm': 'zz'})
        self.assertEqual(r.status_code, 400)
        self.assertTrue(keys(self.s3, PRIV, 'zz_scratch/'))

    def test_delete(self):
        r = self.client.post('/superadmin/atlases/zz_scratch/delete', json={'confirm': 'zz_scratch'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()['done'])
        self.assertEqual(keys(self.s3, PRIV, 'zz_scratch/'), [])
        r = self.client.post('/superadmin/atlases/kennedy/delete', json={'confirm': 'kennedy'})
        self.assertEqual(r.status_code, 409)

    def test_only_scs_admin_even_for_the_atlas_admins(self):
        path = '/superadmin/atlases/{atlas}/delete'
        self.assertIn(path, {getattr(rt, 'path', None) for rt in self.webapp.app.routes})
        self.assertEqual(atlas_auth.required_role(path), atlas_auth.ADMIN)
        # The path parameter is `atlas`, so the auth sees no atlas: only
        # scs-admin passes, not zz_scratch's own admins.
        import webapp_auth
        from types import SimpleNamespace
        req = SimpleNamespace(path_params={'atlas': 'zz_scratch'}, query_params={})
        self.assertIsNone(webapp_auth.request_atlas(req))
        self.assertIsNotNone(atlas_auth.authorize(atlas_auth.ADMIN, None, ['zz_scratch-admin']))
        self.assertIsNone(atlas_auth.authorize(atlas_auth.ADMIN, None, [atlas_auth.SCS_ADMIN_GROUP]))

    def test_page_has_the_delete_button(self):
        r = self.client.get('/superadmin')
        self.assertIn("'/api/superadmin/atlases/' + encodeURIComponent(name) + '/delete'", r.text)
        self.assertIn('btn-danger', r.text)


if __name__ == '__main__':
    unittest.main()
