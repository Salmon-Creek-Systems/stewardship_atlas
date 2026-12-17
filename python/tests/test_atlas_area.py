"""outlets.atlas_area_feature: the admin console's "Download Atlas Area GeoJSON"."""
import datetime
import importlib.util
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

# Other test files leave a MagicMock in sys.modules['outlets'], so load the
# real file under a private name. atlas_area_feature uses only the stdlib.
_spec = importlib.util.spec_from_file_location(
    'outlets_for_area_test', os.path.join(os.path.dirname(__file__), '..', 'outlets.py'))
outlets = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(outlets)


def _config(**extra):
    config = {
        'name': 'testatlas',
        'base_url': 'https://fireatlas.org/testatlas',
        'dataswale': {'bbox': {'west': -124.0, 'south': 40.0, 'east': -123.0, 'north': 41.0}},
    }
    config.update(extra)
    return config


class TestAtlasAreaFeature(unittest.TestCase):

    def test_one_closed_rectangle_matching_the_bbox(self):
        fc = outlets.atlas_area_feature(_config())
        self.assertEqual(fc['type'], 'FeatureCollection')
        self.assertEqual(len(fc['features']), 1)
        geom = fc['features'][0]['geometry']
        self.assertEqual(geom['type'], 'Polygon')
        ring = geom['coordinates'][0]
        self.assertEqual(len(ring), 5)
        self.assertEqual(ring[0], ring[-1])
        self.assertEqual({tuple(c) for c in ring},
                         {(-124.0, 41.0), (-123.0, 41.0), (-123.0, 40.0), (-124.0, 40.0)})

    def test_properties(self):
        fc = outlets.atlas_area_feature(_config(description='A test', version_string='staging'),
                                        today=datetime.date(2026, 12, 17))
        p = fc['features'][0]['properties']
        self.assertEqual(p['atlas'], 'testatlas')
        self.assertEqual(p['description'], 'A test')
        self.assertNotIn('title', p)            # absent from config, so left out
        self.assertEqual(p['bbox'], {'west': -124.0, 'south': 40.0, 'east': -123.0, 'north': 41.0})
        self.assertEqual(p['atlas_url'], 'https://fireatlas.org/testatlas')
        self.assertEqual(p['version'], 'staging')
        self.assertEqual(p['generated'], '2026-12-17')
        self.assertEqual(p['source'], 'Stewardship Atlas')

    def test_area_is_sane(self):
        # A 1°×1° cell at 40–41°N is about 111.2 km × 84.8 km ≈ 9,400 km².
        p = outlets.atlas_area_feature(_config())['features'][0]['properties']
        self.assertAlmostEqual(p['area_km2'], 9400, delta=50)
        self.assertAlmostEqual(p['area_acres'] / p['area_km2'], 247.105, places=2)


if __name__ == '__main__':
    unittest.main()
