"""The layer view: one vector layer on a basemap, rendered per request
(layer_view.py, GET /layer_view/{atlas}/{version}/{layer}).
"""
import json
import os
import re
import sys
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import layer_view  # noqa: E402

CONFIG = {
    "name": "testatlas",
    "base_url": "https://fireatlas.org/testatlas",
    "app_url": "/api",
    "title": "Test Atlas",
    "dataswale": {
        "bbox": {"west": -124.0, "south": 40.0, "east": -123.9, "north": 40.1},
        "layers": [
            {"name": "roads", "geometry_type": "linestring", "access": ["public"],
             "color": [200, 0, 0], "display_name": "Roads"},
            {"name": "notes", "geometry_type": "point", "access": ["admin"]},
            {"name": "buildings", "geometry_type": "polygon", "access": ["public"]},
            {"name": "dem", "geometry_type": "raster", "access": ["public"]},
        ]},
    "assets": {
        "webmap": {"type": "outlet", "in_layers": ["dem", "roads", "buildings"],
                   "config": {"fetch_type": "webmap"}},
    },
}


def config():
    return json.loads(json.dumps(CONFIG))


class TestChecks(unittest.TestCase):
    def test_names(self):
        layer_view.check_request('staging', 'roads')
        layer_view.check_request('2026-12-01T10-00-00', 'roads')
        for version, layer in [('../x', 'roads'), ('staging', '../roads'),
                               ('', 'roads'), ('staging', 'a/b')]:
            with self.assertRaises(layer_view.LayerViewError):
                layer_view.check_request(version, layer)

    def test_unknown_and_raster_layers_are_refused(self):
        with self.assertRaises(layer_view.LayerViewError) as e:
            layer_view.layer_def(config(), 'nope')
        self.assertEqual(e.exception.status, 404)
        with self.assertRaises(layer_view.LayerViewError) as e:
            layer_view.layer_def(config(), 'dem')
        self.assertEqual(e.exception.status, 400)

    def test_who_may_open_it(self):
        import atlas_auth
        c = config()
        self.assertEqual(layer_view.required_role(c, 'roads', 'current'), atlas_auth.PUBLIC)
        self.assertEqual(layer_view.required_role(c, 'roads', '2026-12-01T10-00-00'), atlas_auth.PUBLIC)
        # Staging is unpublished work; a protected layer is never public.
        self.assertEqual(layer_view.required_role(c, 'roads', 'staging'), atlas_auth.INTERNAL)
        self.assertEqual(layer_view.required_role(c, 'notes', 'current'), atlas_auth.INTERNAL)

    def test_base_goes_first_in_head(self):
        html = layer_view.inject_base('<html><head><link href="css/a.css"></head></html>',
                                      layer_view.base_href('kennedy', 'current'))
        self.assertLess(html.index('<base href="/kennedy/current/outlets/webmap/">'),
                        html.index('css/a.css'))


class TestRender(unittest.TestCase):
    def setUp(self):
        pytest.importorskip('duckdb')
        pytest.importorskip('gspread')

    def render(self, layer='roads', version='staging'):
        return layer_view.render(config(), layer, version)

    def map_config(self, html):
        m = re.search(r'const MAP_CONFIG = (\{.*?\n\});', html, re.S)
        return json.loads(m.group(1))

    def test_only_the_one_layer_is_on_the_map(self):
        html = self.render()
        style = self.map_config(html)['style']
        self.assertEqual(list(style['sources']), ['roads'])
        self.assertEqual(style['sources']['roads']['data'], '../../layers/roads/roads.geojson')
        self.assertEqual({l['source'] for l in style['layers']}, {'roads'})
        # In the layer's own colour, as on the webmap.
        self.assertIn('rgb(200, 0, 0)', json.dumps(style['layers']))

    def test_relative_urls_resolve_inside_the_version(self):
        html = self.render(version='current')
        self.assertIn('<base href="/testatlas/current/outlets/webmap/">', html)
        self.assertIn("src=\"js/webmap.js\"", html)

    def test_title_and_basemaps(self):
        html = self.render()
        self.assertIn('<title>Roads · ', html)
        # No LIDAR option: the view has no basemap layer of its own.
        self.assertNotIn('LIDAR Hillshade', html)
        self.assertIn('<option value="usgs">', html)


@pytest.mark.skipif(sys.version_info < (3, 10), reason="webapp needs Python 3.10+")
class TestRoute(unittest.TestCase):
    def setUp(self):
        pytest.importorskip('fastapi')
        from fastapi.testclient import TestClient
        os.environ.setdefault("SWALES_ROOT", "/fake/swales")
        import webapp
        import webapp_auth
        self.webapp_auth = webapp_auth

        @contextmanager
        def config_session(swale, purpose):
            yield SimpleNamespace(config=config())

        p = patch.object(webapp, '_config_session', config_session)
        p.start()
        self.addCleanup(p.stop)
        self.client = TestClient(webapp.app, raise_server_exceptions=False)

    def test_renders_a_page(self):
        r = self.client.get('/layer_view/testatlas/staging/roads')
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn('text/html', r.headers['content-type'])
        self.assertIn('<base href="/testatlas/staging/outlets/webmap/">', r.text)
        self.assertEqual(r.headers['cache-control'], 'private, no-store')

    def test_errors(self):
        self.assertEqual(self.client.get('/layer_view/testatlas/staging/nope').status_code, 404)
        self.assertEqual(self.client.get('/layer_view/testatlas/staging/dem').status_code, 400)
        self.assertEqual(self.client.get('/layer_view/testatlas/-x/roads').status_code, 400)

    def test_staging_needs_a_login_and_a_published_public_layer_does_not(self):
        with patch.object(self.webapp_auth, 'enabled', lambda: True), \
             patch.object(self.webapp_auth, 'session_claims', lambda request: None):
            r = self.client.get('/layer_view/testatlas/staging/roads')
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.json()['error'], 'login_required')
            self.assertEqual(self.client.get('/layer_view/testatlas/current/notes').status_code, 401)
            self.assertEqual(self.client.get('/layer_view/testatlas/current/roads').status_code, 200)

    def test_a_member_may_view_staging(self):
        claims = {'cognito:groups': ['testatlas-internal']}
        with patch.object(self.webapp_auth, 'enabled', lambda: True), \
             patch.object(self.webapp_auth, 'session_claims', lambda request: claims):
            self.assertEqual(self.client.get('/layer_view/testatlas/staging/roads').status_code, 200)
