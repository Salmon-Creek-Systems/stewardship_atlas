"""member_routes: which of a version's directories are private, and the
KeyValueStore entries that let the viewer function serve them to members."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import member_routes  # noqa: E402

V1 = '2026-12-01_09-00-00'
V2 = '2026-12-18_10-00-00'
PRIV = 'priv-bucket'
OUT = 'out-bucket'


def _config():
    def outlet(fetch_type, access=None, nested=False):
        asset = {'type': 'outlet'}
        if nested:
            asset['config'] = {'fetch_type': fetch_type}
            if access is not None:
                asset['config']['access'] = access
        else:
            asset['fetch_type'] = fetch_type
            if access is not None:
                asset['access'] = access
        return asset
    return {
        'name': 'scvfd',
        'cloud': {'private_bucket': PRIV, 'outlets_bucket': OUT},
        'assets': {
            'webmap': outlet('webmap', ['public']),
            'private_webmap': outlet('webmap', ['admin', 'technical']),
            'console': outlet('console', ['public', 'internal', 'admin'], nested=True),
            'sqldb': outlet('sql_duckdb'),                       # undeclared: members
            'sqlquery': outlet('sqlquery', 'technical'),
            'webedit': outlet('webedit', ['admin']),             # a tool: staging only
            'config_edit': outlet('config_editor', ['technical']),
            'dem': {'type': 'inlet', 'fetch_type': 'dem'},
        },
    }


OUTLET_VERSIONS = {'webmap': V2, 'private_webmap': V1, 'console': V2, 'sqldb': V2,
                   'sqlquery': V1, 'webedit': V2, 'config_edit': V2}
LAYER_VERSIONS = {'roads': V1, 'private_notes': V1, 'regions': V2}
ACCESS = {'roads': ['public'], 'private_notes': ['admin'], 'regions': ['internal']}


def test_private_outlets():
    assert member_routes.private_outlets(_config(), OUTLET_VERSIONS) == {
        'console/internal': V2,      # the members console inside the public outlet
        'private_webmap': V1,        # unchanged since V1: points at V1's archive
        'sqldb': V2,
        'sqlquery': V1,
    }


def test_private_layers():
    assert member_routes.private_layers(_config(), LAYER_VERSIONS, ACCESS) == {
        'private_notes': V1, 'regions': V2}


def test_plan_writes_version_current_and_stamp_tiers():
    summary = {'outlet_versions': OUTLET_VERSIONS, 'layer_versions': LAYER_VERSIONS,
               'access_by_layer': ACCESS}
    version, current = member_routes.plan(_config(), V2, summary)
    assert set(version) == {f'scvfd/{V2}/outlets', f'scvfd/{V2}/layers', 'scvfd/layers'}
    assert json.loads(version[f'scvfd/{V2}/layers']) == {'private_notes': V1, 'regions': V2}
    assert json.loads(version['scvfd/layers']) == {'private_notes': 'internal',
                                                   'regions': 'internal'}
    assert set(current) == {'scvfd/current/outlets', 'scvfd/current/layers'}
    assert current['scvfd/current/outlets'] == version[f'scvfd/{V2}/outlets']


def test_an_empty_private_part_still_clears_current():
    version, current = member_routes.plan(
        {'name': 'kennedy', 'assets': {}, 'cloud': {'private_bucket': PRIV}}, V2, {})
    assert current == {'kennedy/current/outlets': '{}', 'kennedy/current/layers': '{}'}


def test_a_value_over_the_limit_refuses_to_publish():
    many = {f'layer_with_a_long_name_{i:03d}': V1 for i in range(40)}
    with pytest.raises(ValueError, match='over the KeyValueStore'):
        member_routes.version_entries('scvfd', V2, {}, many)


class FakeKvs:
    """describe/update/get as the cloudfront-keyvaluestore client has them."""

    class Error(Exception):
        def __init__(self, code):
            super().__init__(code)
            self.response = {'Error': {'Code': code}}

    def __init__(self, store=None, conflicts=0):
        self.store = dict(store or {})
        self.etag = 1
        self.conflicts = conflicts

    def describe_key_value_store(self, KvsARN):
        return {'ETag': str(self.etag)}

    def update_keys(self, KvsARN, IfMatch, Puts):
        if self.conflicts:
            self.conflicts -= 1
            self.etag += 1
            raise self.Error('ConflictException')
        assert IfMatch == str(self.etag)
        for put in Puts:
            self.store[put['Key']] = put['Value']
        self.etag += 1

    def get_key(self, KvsARN, Key):
        if Key not in self.store:
            raise self.Error('ResourceNotFoundException')
        return {'Key': Key, 'Value': self.store[Key]}


def test_write_retries_a_conflict(monkeypatch):
    monkeypatch.setattr(member_routes.time, 'sleep', lambda s: None)
    kvs = FakeKvs(conflicts=2)
    result = member_routes.write_entries({'a': '1', 'b': '2'}, arn='arn', client=kvs)
    assert result == {'status': 'ok', 'keys': 2}
    assert kvs.store == {'a': '1', 'b': '2'}


def test_write_gives_up_after_repeated_conflicts(monkeypatch):
    monkeypatch.setattr(member_routes.time, 'sleep', lambda s: None)
    with pytest.raises(FakeKvs.Error):
        member_routes.write_entries({'a': '1'}, arn='arn', client=FakeKvs(conflicts=9))


def test_no_store_configured_skips(monkeypatch):
    monkeypatch.delenv('ATLAS_KVS_ARN', raising=False)
    assert member_routes.write_entries({'a': '1'})['status'] == 'skipped'


def test_rollback_copies_the_versions_entries_to_current():
    kvs = FakeKvs({f'scvfd/{V1}/outlets': '{"private_webmap":"%s"}' % V1,
                   f'scvfd/{V1}/layers': '{}',
                   'scvfd/current/outlets': '{"stale":"x"}'})
    member_routes.current_from_version('scvfd', V1, arn='arn', client=kvs)
    assert kvs.store['scvfd/current/outlets'] == '{"private_webmap":"%s"}' % V1
    assert kvs.store['scvfd/current/layers'] == '{}'


def test_rollback_to_a_version_from_before_member_routes_clears_current():
    kvs = FakeKvs({'scvfd/current/outlets': '{"private_webmap":"x"}'})
    member_routes.current_from_version('scvfd', V1, arn='arn', client=kvs)
    assert kvs.store['scvfd/current/outlets'] == '{}'
    assert kvs.store['scvfd/current/layers'] == '{}'
