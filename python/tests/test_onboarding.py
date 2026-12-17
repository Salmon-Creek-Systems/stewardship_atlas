"""Partner onboarding: invites, the partner's account, the form check, and the
invite-gated create (onboarding.py, webapp_onboarding.py, webapp.py)."""
import json
import os
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

import atlas_auth  # noqa: E402
import onboarding  # noqa: E402
from fake_s3 import FakeS3  # noqa: E402
from test_atlas_users import FakeCognito, POOL  # noqa: E402

BUCKET = 'privb'
CONFIG_DIR = Path(__file__).resolve().parents[2] / 'configuration'
SETTINGS = {'form_url': 'https://docs.google.com/forms/d/e/X/viewform',
            'prefill': {'atlas_id': 'entry.111', 'atlas_name': None, 'email': 'entry.333'},
            'response_sheet_id': 'sheet1', 'atlas_id_column': 'Atlas ID', 'require_form': True}
SHEET = [['Timestamp', 'Organization', 'Atlas ID'],
         ['12/14/2026 10:00', 'Ridge FSC', ' Ridgefsc ']]


class Base(unittest.TestCase):
    def setUp(self):
        self.s3 = FakeS3()
        self.c = FakeCognito()
        for p in (patch('atlas_store._s3', lambda: self.s3),
                  patch('atlas_users.cognito_client', lambda: self.c),
                  patch.dict(os.environ, {'ATLAS_PRIVATE_BUCKET': BUCKET, 'USER_POOL_ID': POOL})):
            p.start()
            self.addCleanup(p.stop)

    def invite(self, **kw):
        return onboarding.create_invite('Ridge FSC', 'Pat@Example.org', 'scs', **kw)


class TestInvites(Base):
    def test_create_read_and_view(self):
        inv = self.invite()
        self.assertEqual(inv['status'], onboarding.OPEN)
        self.assertEqual(inv['email'], 'pat@example.org')
        self.assertEqual(onboarding.get_invite(inv['token'])['partner'], 'Ridge FSC')
        view = onboarding.public_view(inv)
        self.assertNotIn('created_by', view)
        self.assertNotIn('token', view)
        self.assertEqual([i['token'] for i in onboarding.list_invites()], [inv['token']])

    def test_bad_and_unknown_tokens(self):
        for token in ('', 'short', '../../etc', 'x' * 100):
            with self.assertRaises(onboarding.OnboardingError) as e:
                onboarding.get_invite(token)
            self.assertEqual(e.exception.status, 404)
        with self.assertRaises(onboarding.OnboardingError):
            onboarding.get_invite('A' * 24)

    def test_used_and_expired_invites_are_refused(self):
        inv = self.invite()
        onboarding.mark_used(inv, 'ridgefsc', 'job1', 'pat')
        with self.assertRaises(onboarding.OnboardingError) as e:
            onboarding.open_invite(inv['token'])
        self.assertEqual(e.exception.status, 409)
        old = self.invite(days=1)
        with patch('onboarding._now', lambda: onboarding._parse(old['expires_at']) + timedelta(seconds=1)):
            with self.assertRaises(onboarding.OnboardingError) as e:
                onboarding.open_invite(old['token'])
        self.assertEqual(e.exception.status, 410)


class TestAccount(Base):
    def test_one_password_account_per_invite_in_no_group(self):
        inv = self.invite()
        onboarding.make_account(inv['token'], 'ridge_admin', 'longenough')
        self.assertEqual(self.c.users['ridge_admin']['status'], 'CONFIRMED')
        self.assertFalse(any('ridge_admin' in m for m in self.c.groups.values()))
        with self.assertRaises(onboarding.OnboardingError) as e:
            onboarding.make_account(inv['token'], 'second', 'longenough')
        self.assertEqual(e.exception.status, 409)
        self.assertNotIn('second', self.c.users)

    def test_an_existing_username_is_never_taken_over(self):
        self.c.add_user('scvfd', groups=['scvfd-admin'])
        inv = self.invite()
        with self.assertRaises(onboarding.OnboardingError) as e:
            onboarding.make_account(inv['token'], 'scvfd', 'longenough')
        self.assertEqual(e.exception.status, 409)
        self.assertIsNone(self.c.users['scvfd']['password'])
        self.assertNotIn('account', onboarding.get_invite(inv['token']))

    def test_a_used_invite_makes_no_account(self):
        inv = self.invite()
        onboarding.mark_used(inv, 'ridgefsc', 'job1', 'pat')
        with self.assertRaises(onboarding.OnboardingError):
            onboarding.make_account(inv['token'], 'late', 'longenough')


class TestForm(unittest.TestCase):
    def test_matches_the_atlas_id_column_loosely(self):
        self.assertTrue(onboarding.form_submitted(SETTINGS, 'ridgefsc', rows=SHEET))
        self.assertFalse(onboarding.form_submitted(SETTINGS, 'ridge', rows=SHEET))
        self.assertFalse(onboarding.form_submitted(SETTINGS, 'ridgefsc', rows=[]))

    def test_a_missing_column_or_sheet_is_a_setup_error(self):
        with self.assertRaises(onboarding.OnboardingError) as e:
            onboarding.form_submitted(SETTINGS, 'ridgefsc', rows=[['Timestamp']])
        self.assertEqual(e.exception.status, 503)
        with self.assertRaises(onboarding.OnboardingError):
            onboarding.form_submitted({**SETTINGS, 'response_sheet_id': None}, 'ridgefsc')

    def test_require_form_false_skips_the_check(self):
        self.assertTrue(onboarding.form_submitted({**SETTINGS, 'require_form': False}, 'x', rows=[]))

    def test_form_link_prefills_only_known_entries(self):
        link = onboarding.form_link(SETTINGS, slug='ridgefsc', name='Ridge', email='p@x.org')
        self.assertIn('entry.111=ridgefsc', link)
        self.assertIn('entry.333=p%40x.org', link)
        self.assertIn('embedded=true', link)
        self.assertNotIn('Ridge&', link)
        link = onboarding.form_link({**SETTINGS, 'prefill': {'atlas_link': 'entry.9', 'organization': 'entry.8'}},
                                    slug='x', link='https://fireatlas.org/x/', organization='Ridge FSC')
        self.assertIn('entry.9=https%3A%2F%2Ffireatlas.org%2Fx%2F', link)
        self.assertIn('entry.8=Ridge+FSC', link)

    def test_the_checked_in_settings_load(self):
        settings = onboarding.load_settings(CONFIG_DIR)
        self.assertTrue(settings['form_url'].endswith('/viewform'))
        self.assertLessEqual({'atlas_id', 'atlas_name', 'email'}, set(settings['prefill']))
        self.assertTrue(settings['prefill']['atlas_name'].startswith('entry.'))
        self.assertTrue(settings['prefill']['atlas_link'].startswith('entry.'))
        self.assertEqual(settings['atlas_id_column'], 'Fire Atlas Link')
        self.assertIn(settings['require_form'], (True, False))

    def test_the_link_names_the_slug(self):
        self.assertTrue(onboarding.names_slug('https://fireatlas.org/ridgefsc/', 'ridgefsc'))
        self.assertTrue(onboarding.names_slug('fireatlas.org/RidgeFSC', 'ridgefsc'))
        self.assertTrue(onboarding.names_slug('ridgefsc', 'ridgefsc'))
        self.assertFalse(onboarding.names_slug('https://fireatlas.org/ridgefsc2/', 'ridgefsc'))
        self.assertFalse(onboarding.names_slug('https://ridgefsc.example.org/', 'ridgefsc'))
        self.assertFalse(onboarding.names_slug('', 'ridgefsc'))
        rows = [['Timestamp', 'Fire Atlas Link '], ['t', 'https://fireatlas.org/ridgefsc/']]
        self.assertTrue(onboarding.form_submitted({**SETTINGS, 'atlas_id_column': 'Fire Atlas Link'},
                                                  'ridgefsc', rows=rows))


class TestRoutes(Base):
    BBOX = {"west": -124.0, "east": -123.8, "south": 40.16, "north": 40.26}
    CLAIMS = {'cognito:username': 'google_111', 'email': 'pat@example.org', 'exp': 9e9}

    def setUp(self):
        super().setUp()
        import pytest
        pytest.importorskip('fastapi')
        from fastapi.testclient import TestClient
        os.environ.setdefault('SWALES_ROOT', '/fake/swales')
        import webapp
        from test_job_endpoints import FakeSqs, URLS
        self.sqs = FakeSqs()
        self.claims = None
        self.rows = SHEET
        for p in (patch.object(webapp, '_job_clients', lambda: (self.s3, self.sqs, BUCKET, URLS)),
                  patch.object(webapp, '_wake_render_worker', lambda: None),
                  patch('atlas_workspace.is_seeded', lambda *a: False),
                  patch('webapp_auth.session_claims', lambda request: self.claims),
                  patch('onboarding.load_settings', lambda *a: dict(SETTINGS)),
                  patch('onboarding._sheet_rows', lambda sheet_id: self.rows)):
            p.start()
            self.addCleanup(p.stop)
        self.c.add_user('google_111', email='pat@example.org', status='EXTERNAL_PROVIDER')
        self.client = TestClient(webapp.app, raise_server_exceptions=False)
        self.webapp = webapp

    def create(self, token, slug='ridgefsc', **extra):
        return self.client.post(f'/onboarding/create/{token}', json={
            'name': 'Ridge FSC', 'slug': slug, 'starter': 'simple', 'bbox': self.BBOX, **extra})

    SCS = {'cognito:username': 'google_999', 'email': 'scot@example.org', 'exp': 9e9,
           'cognito:groups': ['scs-admin']}

    def test_someone_else_with_a_google_account_is_made_admin_now(self):
        inv = self.invite()
        self.claims = self.SCS   # an SCS admin driving the page on a call
        r = self.create(inv['token'], admin_email=' Pat@Example.org ')
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['admin'], {'username': 'google_111'})
        self.assertIn('google_111', self.c.groups['ridgefsc-admin'])
        self.assertNotIn('google_999', self.c.groups['ridgefsc-admin'])
        stored = onboarding.get_invite(inv['token'])
        self.assertEqual((stored['status'], stored['admin_email'], stored['used_by']),
                         ('used', 'pat@example.org', 'google_999'))

    def test_someone_else_without_an_account_gets_a_pending_admin_invite(self):
        import atlas_users
        inv = self.invite()
        self.claims = self.SCS
        r = self.create(inv['token'], admin_email='new@example.org')
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['admin'], {'invited': 'new@example.org'})
        self.assertEqual(self.c.groups['ridgefsc-admin'], set())
        self.assertEqual(atlas_users.read_invites()['new@example.org']['ridgefsc']['role'], 'admin')
        # Their first Google sign-in applies it.
        self.c.add_user('google_555', email='new@example.org', status='EXTERNAL_PROVIDER')
        joined = atlas_users.apply_invites({'cognito:username': 'google_555', 'email': 'new@example.org',
                                            'identities': [{'providerName': 'Google'}]}, client=self.c)
        self.assertEqual(joined, ['ridgefsc'])
        self.assertIn('google_555', self.c.groups['ridgefsc-admin'])

    def test_a_bad_admin_email_builds_nothing(self):
        inv = self.invite()
        self.claims = self.SCS
        r = self.create(inv['token'], admin_email='not-an-email')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.sqs.sent, [])
        self.assertEqual(onboarding.get_invite(inv['token'])['status'], onboarding.OPEN)

    def test_someone_else_still_needs_the_driver_logged_in(self):
        inv = self.invite()
        r = self.create(inv['token'], admin_email='pat@example.org')
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.sqs.sent, [])

    def test_route_roles(self):
        paths = {getattr(r, 'path', None) for r in self.webapp.app.routes}
        for path in ('/onboarding/invite/{token}', '/onboarding/account/{token}',
                     '/onboarding/form_status/{token}', '/onboarding/create/{token}'):
            self.assertIn(path, paths)
            self.assertEqual(atlas_auth.required_role(path), atlas_auth.PUBLIC)
        # Making invites names no atlas, so it is scs-admin only.
        self.assertIn('/onboarding/invites', paths)
        self.assertEqual(atlas_auth.required_role('/onboarding/invites'), atlas_auth.ADMIN)
        self.assertIsNotNone(atlas_auth.authorize(atlas_auth.ADMIN, None, ['kennedy-admin']))
        # Plain /create_atlas is still scs-admin only.
        self.assertEqual(atlas_auth.required_role('/create_atlas'), atlas_auth.ADMIN)

    def test_invite_view_and_form_status(self):
        inv = self.invite()
        r = self.client.get(f"/onboarding/invite/{inv['token']}")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['partner'], 'Ridge FSC')
        self.assertEqual(r.json()['form']['prefill']['atlas_id'], 'entry.111')
        self.assertEqual(self.client.get('/onboarding/invite/' + 'A' * 24).status_code, 404)
        r = self.client.get(f"/onboarding/form_status/{inv['token']}?slug=ridgefsc")
        self.assertTrue(r.json()['submitted'])
        r = self.client.get(f"/onboarding/form_status/{inv['token']}?slug=other")
        self.assertFalse(r.json()['submitted'])

    def test_account_route(self):
        inv = self.invite()
        r = self.client.post(f"/onboarding/account/{inv['token']}",
                             json={'username': 'ridge_admin', 'password': 'longenough'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn('longenough', r.text)
        r = self.client.post(f"/onboarding/account/{inv['token']}",
                             json={'username': 'again', 'password': 'longenough'})
        self.assertEqual(r.status_code, 409)

    def test_create_needs_a_login(self):
        inv = self.invite()
        r = self.create(inv['token'])
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.sqs.sent, [])

    def test_create_needs_the_form(self):
        inv = self.invite()
        self.claims = self.CLAIMS
        r = self.create(inv['token'], slug='nobodysent')
        self.assertEqual(r.status_code, 409)
        self.assertIn('onboarding form', r.json()['detail'])
        self.assertEqual(self.sqs.sent, [])
        self.assertEqual(onboarding.get_invite(inv['token'])['status'], onboarding.OPEN)

    def test_create_builds_once_and_makes_the_partner_admin(self):
        inv = self.invite()
        self.claims = self.CLAIMS
        r = self.create(inv['token'])
        self.assertEqual(r.status_code, 200, r.text)
        [(url, msg)] = self.sqs.sent
        self.assertEqual(msg['atlas'], 'ridgefsc')
        self.assertIn('google_111', self.c.groups['ridgefsc-admin'])
        self.assertIn('ridgefsc-internal', self.c.groups)
        stored = onboarding.get_invite(inv['token'])
        self.assertEqual((stored['status'], stored['atlas'], stored['used_by']),
                         ('used', 'ridgefsc', 'google_111'))
        job = json.loads(self.s3.get_object(Bucket=BUCKET, Key=f"ridgefsc/jobs/{msg['id']}.json")['Body'].read())
        self.assertEqual(job['requested_by'], 'google_111')
        r = self.create(inv['token'], slug='ridgefsc2')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(self.sqs.sent), 1)

    def test_bad_slug_leaves_the_invite_open(self):
        inv = self.invite()
        self.claims = self.CLAIMS
        r = self.create(inv['token'], slug='9bad')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(onboarding.get_invite(inv['token'])['status'], onboarding.OPEN)

    def test_scs_admin_makes_an_invite(self):
        self.claims = {'cognito:username': 'sfm', 'email': 'scs@example.org'}
        r = self.client.post('/onboarding/invites', json={'partner': 'Hill VFD'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()['link'].startswith('/create?invite='))
        self.assertEqual(self.client.get('/onboarding/invites').json()['invites'][0]['partner'], 'Hill VFD')


if __name__ == '__main__':
    unittest.main()
