"""
Test the starter bundles — the templates every /create atlas is born from.

Publishing follows each outlet's `access`, so a starter's public outlets go out
on the first publish of every atlas made from it. Their layers must say they are
public: one declared non-public but referenced by a public map routes to the
private bucket, leaving a dead layer on the page (kennedy's lidar_basemap).

Pure JSON — no markdown, no boto3, no atlas imports. Runs anywhere.
"""
import glob
import json
import os
import unittest
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / 'configuration'

STARTERS = sorted(glob.glob(str(CONFIG / '*_starter.json')))
SHARED_LAYERS = json.loads((CONFIG / 'shared_layers_config.json').read_text())
SHARED_OUTLETS = json.loads((CONFIG / 'shared_outlets_config.json').read_text())


def load(path):
    return json.loads(Path(path).read_text())


def layer_access(starter, name):
    """Declared access for one layer, or None if it says nothing."""
    layer = starter['layers'][name]
    if layer.get('access'):
        return layer['access']
    shared = SHARED_LAYERS.get(layer.get('layer_def', name), {})
    return shared.get('access')


def outlet_access(asset):
    """Declared access for one outlet, from itself or its shared template."""
    return asset.get('access') or SHARED_OUTLETS.get(asset.get('config_def'), {}).get('access')


def public_outlets(starter):
    return [n for n, a in starter['assets'].items()
            if a.get('type') == 'outlet' and 'public' in (outlet_access(a) or [])]


class TestEveryStarter(unittest.TestCase):
    def test_the_basics_publish(self):
        for path in STARTERS:
            with self.subTest(starter=os.path.basename(path)):
                self.assertLessEqual({'webmap', 'console', '3dview'},
                                     set(public_outlets(load(path))))

    def test_public_outlets_only_carry_declared_public_layers(self):
        for path in STARTERS:
            starter = load(path)
            for name in public_outlets(starter):
                for layer in starter['assets'][name].get('in_layers') or []:
                    with self.subTest(starter=os.path.basename(path),
                                      outlet=name, layer=layer):
                        self.assertIn('public', layer_access(starter, layer) or [])

    def test_pdf_outlets_are_never_public(self):
        """GeoPDF outlets are large, QGIS-only, and admin-tier output."""
        for path in STARTERS:
            starter = load(path)
            for name in public_outlets(starter):
                shared = SHARED_OUTLETS.get(starter['assets'][name].get('config_def'), {})
                with self.subTest(starter=os.path.basename(path), outlet=name):
                    self.assertNotEqual(shared.get('data_type'), 'geopdf')


class TestFieldTripStarter(unittest.TestCase):
    def setUp(self):
        self.starter = load(CONFIG / 'fieldtrip_starter.json')

    def test_regions_stays_admin(self):
        # Regions drive runbook pages; they are not public map furniture.
        self.assertEqual(layer_access(self.starter, 'regions'), ['admin'])

    def test_regions_is_not_on_the_webmap(self):
        self.assertNotIn('regions', self.starter['assets']['webmap']['in_layers'])

    def test_runbook_points_at_a_layer_that_exists(self):
        runbook = self.starter['assets']['qgis_runbook']
        self.assertIn(runbook['regions_layer'], self.starter['layers'])

    def test_every_layer_declares_access(self):
        for name in self.starter['layers']:
            with self.subTest(layer=name):
                self.assertIsNotNone(layer_access(self.starter, name))


if __name__ == '__main__':
    unittest.main()
