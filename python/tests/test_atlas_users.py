"""People on an atlas (atlas_users) and the People panel's routes (webapp_people)."""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

import atlas_auth  # noqa: E402
import atlas_users  # noqa: E402
from fake_s3 import FakeS3  # noqa: E402

POOL = 'us-east-1_test'
BUCKET = 'privb'


class CognitoError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {'Error': {'Code': code, 'Message': code}}


class FakeCognito:
    """The handful of cognito-idp calls atlas_users makes, with real error codes."""

    def __init__(self):
        self.users = {}    # username -> {'attrs': {}, 'status': ..., 'password': ...}
        self.groups = {}   # group -> set(usernames)

    def add_user(self, username, email='', status='CONFIRMED', groups=()):
        self.users[username] = {'attrs': {'email': email} if email else {}, 'status': status,
                                'password': None}
        for g in groups:
            self.groups.setdefault(g, set()).add(username)

    def _user(self, username):
        if username not in self.users:
            raise CognitoError('UserNotFoundException')
        u = self.users[username]
        return {'Username': username, 'UserStatus': u['status'], 'Enabled': True,
                'Attributes': [{'Name': k, 'Value': v} for k, v in u['attrs'].items()]}

    def _group(self, name):
        if name not in self.groups:
            raise CognitoError('ResourceNotFoundException')
        return self.groups[name]

    def list_users_in_group(self, UserPoolId, GroupName, Limit, NextToken=None):
        return {'Users': [self._user(u) for u in sorted(self._group(GroupName))]}

    def list_users(self, UserPoolId, Filter, Limit):
        email = Filter.split('"')[1]
        return {'Users': [self._user(u) for u, d in self.users.items()
                          if d['attrs'].get('email') == email]}

    def admin_get_user(self, UserPoolId, Username):
        u = self._user(Username)
        return {'Username': Username, 'UserStatus': u['UserStatus'],
                'UserAttributes': u['Attributes']}

    def admin_list_groups_for_user(self, UserPoolId, Username, Limit, NextToken=None):
        self._user(Username)
        return {'Groups': [{'GroupName': g} for g, m in sorted(self.groups.items())
                           if Username in m]}

    def admin_add_user_to_group(self, UserPoolId, Username, GroupName):
        self._user(Username)
        self._group(GroupName).add(Username)

    def admin_remove_user_from_group(self, UserPoolId, Username, GroupName):
        self._group(GroupName).discard(Username)

    def admin_create_user(self, UserPoolId, Username, UserAttributes, TemporaryPassword,
                          MessageAction):
        if Username in self.users:
            raise CognitoError('UsernameExistsException')
        assert MessageAction == 'SUPPRESS'
        self.users[Username] = {'attrs': {a['Name']: a['Value'] for a in UserAttributes},
                                'status': 'FORCE_CHANGE_PASSWORD', 'password': TemporaryPassword}

    def admin_set_user_password(self, UserPoolId, Username, Password, Permanent):
        self.users[Username].update(password=Password,
                                    status='CONFIRMED' if Permanent else 'FORCE_CHANGE_PASSWORD')

    def create_group(self, GroupName, UserPoolId, Description):
        if GroupName in self.groups:
            raise CognitoError('GroupExistsException')
        self.groups[GroupName] = set()


GOOGLE_CLAIMS = {'cognito:username': 'google_111', 'email': 'pat@example.com',
                 'identities': [{'providerName': 'Google', 'userId': '111'}]}


class Base(unittest.TestCase):
    def setUp(self):
        self.c = FakeCognito()
        self.s3 = FakeS3()
        for p in (patch('atlas_store._s3', lambda: self.s3),
                  patch.dict(os.environ, {'ATLAS_PRIVATE_BUCKET': BUCKET, 'USER_POOL_ID': POOL})):
            p.start()
            self.addCleanup(p.stop)
        self.c.add_user('scvfd', groups=['kennedy-admin'])
        self.c.add_user('google_222', email='lee@example.com', status='EXTERNAL_PROVIDER',
                        groups=['kennedy-internal'])


class TestMembers(Base):
    def test_lists_both_groups_admins_first(self):
        people = atlas_users.members(self.c, POOL, 'kennedy')
        self.assertEqual([(p['username'], p['role'], p['sign_in']) for p in people],
                         [('scvfd', 'admin', 'password'), ('google_222', 'internal', 'google')])

    def test_atlas_without_groups_is_empty_not_an_error(self):
        self.assertEqual(atlas_users.members(self.c, POOL, 'newatlas'), [])

    def test_scs_admin_is_never_listed(self):
        self.c.add_user('scot', groups=[atlas_auth.SCS_ADMIN_GROUP])
        self.assertNotIn('scot', [p['username'] for p in atlas_users.members(self.c, POOL, 'kennedy')])


class TestRoles(Base):
    def test_promote_and_demote(self):
        atlas_users.set_role(self.c, POOL, 'kennedy', 'google_222', 'admin')
        self.assertEqual(self.c.groups['kennedy-admin'], {'scvfd', 'google_222'})
        self.assertEqual(self.c.groups['kennedy-internal'], set())
        atlas_users.set_role(self.c, POOL, 'kennedy', 'scvfd', 'internal')
        self.assertEqual(self.c.groups['kennedy-admin'], {'google_222'})

    def test_last_admin_cannot_be_demoted_or_removed(self):
        with self.assertRaises(atlas_users.PeopleError) as e:
            atlas_users.set_role(self.c, POOL, 'kennedy', 'scvfd', 'internal')
        self.assertEqual(e.exception.status, 409)
        with self.assertRaises(atlas_users.PeopleError):
            atlas_users.remove(self.c, POOL, 'kennedy', 'scvfd')
        self.assertEqual(self.c.groups['kennedy-admin'], {'scvfd'})

    def test_remove_keeps_the_account_and_other_atlases(self):
        self.c.groups['scvfd-internal'] = {'google_222'}
        atlas_users.remove(self.c, POOL, 'kennedy', 'google_222')
        self.assertIn('google_222', self.c.users)
        self.assertEqual(self.c.groups['scvfd-internal'], {'google_222'})
        self.assertNotIn('google_222', self.c.groups['kennedy-internal'])

    def test_bad_role_and_atlas(self):
        for atlas, role in (('kennedy', 'owner'), ('kennedy', atlas_auth.SCS_ADMIN_GROUP),
                            ('../x', 'admin'), ('api', 'admin'), ('a-b', 'admin')):
            with self.assertRaises(atlas_users.PeopleError):
                atlas_users.set_role(self.c, POOL, atlas, 'google_222', role)


class TestPasswordAccounts(Base):
    def test_create_sets_a_permanent_password(self):
        r = atlas_users.add_password_user(self.c, POOL, 'kennedy', 'internal', 'crew1', 'longenough')
        self.assertEqual(r, {'username': 'crew1', 'created': True})
        self.assertEqual(self.c.users['crew1']['status'], 'CONFIRMED')
        self.assertEqual(self.c.users['crew1']['password'], 'longenough')
        self.assertIn('crew1', self.c.groups['kennedy-internal'])

    def test_existing_username_is_added_without_touching_its_password(self):
        self.c.users['scvfd']['password'] = 'original'
        r = atlas_users.add_password_user(self.c, POOL, 'scvfd', 'admin', 'scvfd', '')
        self.assertEqual(r, {'username': 'scvfd', 'created': False})
        self.assertEqual(self.c.users['scvfd']['password'], 'original')
        self.assertIn('scvfd', self.c.groups['scvfd-admin'])  # groups created on the way

    def test_existing_username_with_a_password_is_refused(self):
        with self.assertRaises(atlas_users.PeopleError) as e:
            atlas_users.add_password_user(self.c, POOL, 'kennedy', 'admin', 'scvfd', 'newpassword')
        self.assertEqual(e.exception.status, 409)

    def test_short_password_and_federated_looking_names(self):
        with self.assertRaises(atlas_users.PeopleError):
            atlas_users.add_password_user(self.c, POOL, 'kennedy', 'admin', 'crew2', 'short')
        with self.assertRaises(atlas_users.PeopleError):
            atlas_users.add_password_user(self.c, POOL, 'kennedy', 'admin', 'google_999', 'longenough')
        self.assertNotIn('crew2', self.c.users)


class TestGoogleInvites(Base):
    def test_known_google_user_is_added_now(self):
        r = atlas_users.add_google_user(self.c, POOL, 'kennedy', 'admin', 'Lee@Example.com')
        self.assertEqual(r, {'username': 'google_222'})
        self.assertIn('google_222', self.c.groups['kennedy-admin'])

    def test_unknown_email_becomes_an_invite_applied_at_first_sign_in(self):
        r = atlas_users.add_google_user(self.c, POOL, 'kennedy', 'internal', 'pat@example.com',
                                        invited_by='scvfd')
        self.assertEqual(r, {'invited': 'pat@example.com'})
        self.assertEqual([i['email'] for i in atlas_users.atlas_invites('kennedy')], ['pat@example.com'])
        self.c.add_user('google_111', email='pat@example.com', status='EXTERNAL_PROVIDER')
        self.assertEqual(atlas_users.apply_invites(GOOGLE_CLAIMS, client=self.c), ['kennedy'])
        self.assertIn('google_111', self.c.groups['kennedy-internal'])
        self.assertEqual(atlas_users.read_invites(), {})
        self.assertEqual(atlas_users.apply_invites(GOOGLE_CLAIMS, client=self.c), [])

    def test_a_password_user_with_the_same_email_does_not_get_the_invite(self):
        atlas_users.add_google_user(self.c, POOL, 'kennedy', 'admin', 'pat@example.com')
        self.c.add_user('sneaky', email='pat@example.com')
        claims = {'cognito:username': 'sneaky', 'email': 'pat@example.com'}
        self.assertEqual(atlas_users.apply_invites(claims, client=self.c), [])
        self.assertNotIn('sneaky', self.c.groups['kennedy-admin'])
        self.assertIn('pat@example.com', atlas_users.read_invites())

    def test_password_users_are_not_matched_by_email_at_add_time(self):
        self.c.add_user('crew', email='pat@example.com')
        r = atlas_users.add_google_user(self.c, POOL, 'kennedy', 'admin', 'pat@example.com')
        self.assertEqual(r, {'invited': 'pat@example.com'})
        self.assertNotIn('crew', self.c.groups['kennedy-admin'])

    def test_cancel_and_change_an_invite(self):
        atlas_users.add_google_user(self.c, POOL, 'kennedy', 'internal', 'pat@example.com')
        atlas_users.add_google_user(self.c, POOL, 'scvfd', 'admin', 'pat@example.com')
        atlas_users.set_invite_role('kennedy', 'pat@example.com', 'admin')
        self.assertEqual(atlas_users.atlas_invites('kennedy')[0]['role'], 'admin')
        atlas_users.cancel_invite('kennedy', 'pat@example.com')
        self.assertEqual(atlas_users.atlas_invites('kennedy'), [])
        self.assertEqual(len(atlas_users.atlas_invites('scvfd')), 1)

    def test_identities_claim_as_a_json_string(self):
        self.assertTrue(atlas_users.is_google_identity(
            {'identities': '[{"providerName": "Google"}]'}))
        self.assertFalse(atlas_users.is_google_identity({}))


class TestLoginCallback(Base):
    """webapp_auth.apply_invites: refresh the token when an invite was applied."""
    def setUp(self):
        super().setUp()
        import pytest
        pytest.importorskip('fastapi')
        import webapp_auth
        self.auth = webapp_auth
        p = patch('atlas_users.cognito_client', lambda: self.c)
        p.start()
        self.addCleanup(p.stop)

    def _invite_then_sign_in(self):
        # Invited before their first sign-in, so the add records an invite.
        atlas_users.add_google_user(self.c, POOL, 'kennedy', 'admin', 'pat@example.com')
        self.c.add_user('google_111', email='pat@example.com', status='EXTERNAL_PROVIDER')

    def test_no_invite_keeps_the_token(self):
        with patch.object(self.auth, 'refresh_tokens') as refresh:
            out = self.auth.apply_invites({'id_token': 'old'}, GOOGLE_CLAIMS)
        self.assertEqual(out, ('old', GOOGLE_CLAIMS))
        refresh.assert_not_called()

    def test_invite_applied_then_token_refreshed(self):
        self._invite_then_sign_in()
        fresh = dict(GOOGLE_CLAIMS, **{'cognito:groups': ['kennedy-admin']})
        with patch.object(self.auth, 'refresh_tokens', return_value={'id_token': 'new'}) as refresh, \
                patch.object(self.auth, 'verify', return_value=fresh):
            out = self.auth.apply_invites({'id_token': 'old', 'refresh_token': 'r'}, GOOGLE_CLAIMS)
        refresh.assert_called_once_with('r')
        self.assertEqual(out, ('new', fresh))

    def test_a_failure_never_blocks_the_login(self):
        self._invite_then_sign_in()
        with patch.object(self.auth, 'refresh_tokens', side_effect=RuntimeError('down')):
            out = self.auth.apply_invites({'id_token': 'old', 'refresh_token': 'r'}, GOOGLE_CLAIMS)
        self.assertEqual(out, ('old', GOOGLE_CLAIMS))


class TestRoutes(Base):
    def setUp(self):
        super().setUp()
        import pytest
        pytest.importorskip('fastapi')
        from fastapi.testclient import TestClient
        os.environ.setdefault('SWALES_ROOT', '/fake/swales')
        import webapp
        p = patch('atlas_users.cognito_client', lambda: self.c)
        p.start()
        self.addCleanup(p.stop)
        self.client = TestClient(webapp.app, raise_server_exceptions=False)
        self.webapp = webapp

    def test_people_routes_are_admin_only(self):
        paths = {getattr(r, 'path', None) for r in self.webapp.app.routes}
        for path in ('/people/{swalename}', '/people/{swalename}/add',
                     '/people/{swalename}/role', '/people/{swalename}/remove'):
            self.assertIn(path, paths)
            self.assertEqual(atlas_auth.required_role(path), atlas_auth.ADMIN)
        self.assertIsNotNone(atlas_auth.authorize(atlas_auth.ADMIN, 'kennedy', ['kennedy-internal']))
        self.assertIsNotNone(atlas_auth.authorize(atlas_auth.ADMIN, 'kennedy', ['scvfd-admin']))
        self.assertIsNone(atlas_auth.authorize(atlas_auth.ADMIN, 'kennedy', ['kennedy-admin']))

    def test_list_add_role_remove(self):
        r = self.client.get('/people/kennedy')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()['people']), 2)
        r = self.client.post('/people/kennedy/add', json={
            'method': 'password', 'role': 'internal', 'username': 'crew1', 'password': 'longenough'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn('longenough', r.text)
        r = self.client.post('/people/kennedy/add', json={
            'method': 'google', 'role': 'admin', 'email': 'pat@example.com'})
        self.assertEqual(r.json()['invites'][0]['email'], 'pat@example.com')
        r = self.client.post('/people/kennedy/role', json={'username': 'crew1', 'role': 'admin'})
        self.assertIn('crew1', self.c.groups['kennedy-admin'])
        r = self.client.post('/people/kennedy/remove', json={'email': 'pat@example.com'})
        self.assertEqual(r.json()['invites'], [])
        r = self.client.post('/people/kennedy/remove', json={'username': 'crew1'})
        self.assertNotIn('crew1', self.c.groups['kennedy-admin'])

    def test_refusals_are_json_with_a_detail(self):
        r = self.client.post('/people/kennedy/remove', json={'username': 'scvfd'})
        self.assertEqual(r.status_code, 409)
        self.assertIn('only admin', r.json()['detail'])
        r = self.client.post('/people/kennedy/add', json={'method': 'fax', 'role': 'admin'})
        self.assertEqual(r.status_code, 400)


if __name__ == '__main__':
    unittest.main()
