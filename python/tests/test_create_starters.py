"""GET /create-starters lists each starter with its layer names, for the
/create picker (server env: imports webapp)."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

os.environ.setdefault("SWALES_ROOT", "/fake/swales")
import webapp  # noqa: E402

CONFIG = Path(__file__).resolve().parents[2] / 'configuration'


def test_starters_carry_their_layer_names():
    client = TestClient(webapp.app)
    starters = {s['key']: s for s in client.get('/create-starters').json()['starters']}
    assert 'simple' in starters
    for key, starter in starters.items():
        expected = list(json.loads((CONFIG / f'{key}_starter.json').read_text())['layers'])
        assert starter['layers'] == expected, key
    assert next(iter(starters)) == 'simple'
