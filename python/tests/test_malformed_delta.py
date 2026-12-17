"""A delta that isn't a FeatureCollection of Features.

/delta_upload once stored an uploaded single Feature as-is, and apply_deltas
then failed every refresh of that layer with KeyError 'features'. Now the
upload is normalized (or refused) before it is stored, and apply_deltas sets
an unreadable delta aside in deltas/{layer}/rejected/ and carries on.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

for mod in ('eddies', 'osgeo', 'osgeo.gdal', 'osgeo.ogr', 'osgeo.osr',
            'osgeo.gdal_array', 'matplotlib', 'matplotlib.colors',
            'outlets', 'outlets_qgis_atlas', 'vector_inlets', 'raster_inlets'):
    sys.modules.setdefault(mod, MagicMock())

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

import pytest  # noqa: E402

# Other test files leave a MagicMock in sys.modules for these; use the real ones.
for _name in ('deltas_geojson', 'atlas_workspace'):
    if isinstance(sys.modules.get(_name), MagicMock):
        del sys.modules[_name]
import atlas_workspace  # noqa: E402
import deltas_geojson  # noqa: E402

POINT = {"type": "Point", "coordinates": [-123.5, 39.9]}
FEATURE = {"type": "Feature", "geometry": POINT, "properties": {"name": "A"}}


def fc(*features):
    return {"type": "FeatureCollection", "features": list(features)}


class TestDeltaProblem(unittest.TestCase):
    def test_good(self):
        self.assertEqual(deltas_geojson.delta_problem(fc(FEATURE)), '')
        self.assertEqual(deltas_geojson.delta_problem(fc()), '')

    def test_bad(self):
        for delta in (FEATURE, POINT, [], fc(POINT), {"type": "FeatureCollection"}):
            self.assertTrue(deltas_geojson.delta_problem(delta), delta)

    def test_rejected_is_an_archive_dir(self):
        # Written back like work/, never hydrated into a session.
        self.assertTrue(atlas_workspace.is_archive_path(
            'deltas/roads/rejected/webedit_upload__20261216_000001__create.geojson'))


class TestApplyDeltasSkipsMalformed(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmpdir.name)
        base = self.tmp / "testatlas" / "staging"
        (base / "layers" / "roads").mkdir(parents=True)
        self.deltas = base / "deltas" / "roads"
        (self.deltas / "work").mkdir(parents=True)
        self.config = {"name": "testatlas", "data_root": str(self.tmp),
                       "dataswale": {"versions": ["staging"]}}

    def tearDown(self):
        self.tmpdir.cleanup()

    def write(self, name, obj):
        (self.deltas / name).write_text(json.dumps(obj))

    def test_bad_create_set_aside_good_ones_applied(self):
        self.write("webedit__20260101_000001__create.geojson", fc(FEATURE))
        self.write("webedit_upload__20260101_000002__create.geojson", FEATURE)
        self.write("webedit_upload__20260101_000003__create.geojson", "not json{")
        second = dict(FEATURE, properties={"name": "B"})
        self.write("webedit__20260101_000004__create.geojson", fc(second))

        result = deltas_geojson.apply_deltas(self.config, "roads")

        self.assertEqual([f["properties"]["name"] for f in result["features"]], ["A", "B"])
        rejected = sorted(p.name for p in (self.deltas / "rejected").iterdir())
        self.assertEqual(rejected, ["webedit_upload__20260101_000002__create.geojson",
                                    "webedit_upload__20260101_000003__create.geojson"])
        self.assertEqual(list(self.deltas.glob("*.geojson")), [])

    def test_bad_match_and_delete_set_aside(self):
        self.write("webedit__20260101_000001__create.geojson", fc(FEATURE))
        self.write("sheet_import__20260101_000002__match.geojson", FEATURE)
        self.write("webedit__20260101_000003__delete.geojson", POINT)

        result = deltas_geojson.apply_deltas(self.config, "roads")

        self.assertEqual(len(result["features"]), 1)
        self.assertEqual(len(list((self.deltas / "rejected").iterdir())), 2)


class TestDeltaUploadNormalizes(unittest.TestCase):
    """/delta_upload stores a FeatureCollection whatever arrives (server env)."""

    def setUp(self):
        pytest.importorskip("fastapi")
        from fastapi.testclient import TestClient
        from fake_s3 import FakeS3
        os.environ.setdefault("SWALES_ROOT", "/fake/swales")
        import webapp
        self.s3 = FakeS3()
        # webapp may have been imported against a mocked deltas_geojson.
        for p in (patch.object(webapp, 'deltas_geojson', deltas_geojson),
                  patch('atlas_store._s3', lambda: self.s3),
                  patch.dict(os.environ, {'ATLAS_PRIVATE_BUCKET': 'privb'})):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(webapp.app, raise_server_exceptions=False)

    def upload(self, data):
        body = dict(data, layer="roads", action="create", source="webedit_upload", apply=False)
        return self.client.post('/delta_upload/testatlas', json={"data": body})

    def stored(self):
        keys = [k for (b, k) in self.s3.objects if b == 'privb' and '/deltas/roads/' in k]
        self.assertEqual(len(keys), 1, keys)
        return json.loads(self.s3.objects[('privb', keys[0])]['body'])

    def test_single_feature_is_wrapped(self):
        r = self.upload(FEATURE)
        self.assertEqual(r.status_code, 200, r.text)
        doc = self.stored()
        self.assertEqual(doc['type'], 'FeatureCollection')
        self.assertEqual(doc['features'][0]['properties'], {"name": "A"})
        self.assertEqual((doc['layer'], doc['action']), ('roads', 'create'))
        self.assertNotIn('apply', doc)
        self.assertNotIn('source', doc)
        self.assertEqual(doc['provenance']['feature_count'], 1)

    def test_bare_geometry_is_wrapped(self):
        self.assertEqual(self.upload(POINT).status_code, 200)
        self.assertEqual(self.stored()['features'][0]['geometry'], POINT)

    def test_feature_collection_unchanged(self):
        self.assertEqual(self.upload(fc(FEATURE)).status_code, 200)
        self.assertEqual(len(self.stored()['features']), 1)

    def test_refused_before_anything_is_stored(self):
        for bad in ({"hello": 1}, fc(), fc(POINT)):
            r = self.upload(bad)
            self.assertEqual(r.status_code, 400, (bad, r.text))
        self.assertEqual([k for (b, k) in self.s3.objects if '/deltas/' in k], [])
