"""The road/creek zoom bands live in shared templates (roads_banded,
creeks_banded, overture_roads_banded): new atlases get them from their starter,
and scripts/one_off/road_creek_zoom_bands.py copies the same values into older
atlases."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(REPO / 'scripts' / 'one_off'))

import config_checks  # noqa: E402
import road_creek_zoom_bands as bands  # noqa: E402

CONFIG = REPO / 'configuration'
LAYERS = json.loads((CONFIG / 'shared_layers_config.json').read_text())
INLETS = json.loads((CONFIG / 'shared_inlets_config.json').read_text())
# fieldtrip splits roads by class and styles its own creeks.
BANDED_STARTERS = ('simple', 'nature', 'vfd', 'biochar', 'foresthealth')


def starter(name):
    data = json.loads((CONFIG / f'{name}_starter.json').read_text())
    layers = data['layers']
    if isinstance(layers, list):
        layers = {layer['name']: layer for layer in layers}
    return layers, data['assets']


def built_layer(entry):
    """What atlas.create_config makes of a starter's layer entry."""
    out = config_checks.resolve_shared(LAYERS, entry['layer_def'], 'layer_def') if 'layer_def' in entry else {}
    out.update({k: v for k, v in entry.items() if k not in ('layer_def', 'config')})
    return out


class TestResolveShared(unittest.TestCase):
    TABLE = {'a': {'x': 1, 'y': {'z': 1}, '_comment': 'base'},
             'b': {'layer_def': 'a', 'y': {'z': 2}, '_comment': 'b'},
             'c': {'layer_def': 'b', 'w': 3},
             'loop1': {'layer_def': 'loop2'}, 'loop2': {'layer_def': 'loop1'}}

    def test_chain_overrides_top_level_and_drops_comments(self):
        self.assertEqual(config_checks.resolve_shared(self.TABLE, 'c', 'layer_def'),
                         {'x': 1, 'y': {'z': 2}, 'w': 3})

    def test_returns_a_copy(self):
        out = config_checks.resolve_shared(self.TABLE, 'b', 'layer_def')
        out['y']['z'] = 99
        self.assertEqual(self.TABLE['b']['y']['z'], 2)

    def test_unknown_and_cycles(self):
        with self.assertRaises(KeyError):
            config_checks.resolve_shared(self.TABLE, 'nope', 'layer_def')
        with self.assertRaises(KeyError):
            config_checks.resolve_shared(self.TABLE, 'loop1', 'layer_def')

    def test_existing_templates_resolve_to_themselves(self):
        for name, template in LAYERS.items():
            if 'layer_def' not in template:
                self.assertEqual(config_checks.resolve_shared(LAYERS, name, 'layer_def'),
                                 {k: v for k, v in template.items() if k != '_comment'})


class TestTemplates(unittest.TestCase):
    def test_banded_layers_extend_the_plain_ones(self):
        for name in ('roads', 'creeks'):
            banded = config_checks.resolve_shared(LAYERS, f'{name}_banded', 'layer_def')
            for key, value in LAYERS[name].items():
                self.assertEqual(banded[key], value, (name, key))
            self.assertIn('line-opacity', banded['paint'])
            self.assertEqual(banded['label_minzoom'], 13)

    def test_banded_inlet_keeps_the_base_query_and_canonicalize(self):
        banded = config_checks.resolve_shared(INLETS, 'overture_roads_banded', 'config_def')
        base = INLETS['overture_roads']
        self.assertEqual(banded['inpath_template'], base['inpath_template'])
        self.assertEqual(banded['fetch_type'], base['fetch_type'])
        self.assertEqual(banded['alterations']['canonicalize'], base['alterations']['canonicalize'])
        self.assertEqual(banded['alterations']['vector_width']['map']['trunk'], 11)


class TestStarters(unittest.TestCase):
    def test_new_atlases_get_the_bands_and_widths(self):
        roads_paint = LAYERS['roads_banded']['paint']
        creeks_paint = LAYERS['creeks_banded']['paint']
        for name in BANDED_STARTERS:
            layers, assets = starter(name)
            self.assertEqual(built_layer(layers['roads'])['paint'], roads_paint, name)
            self.assertEqual(built_layer(layers['creeks'])['paint'], creeks_paint, name)
            self.assertEqual(assets['public_roads']['config_def'], 'overture_roads_banded', name)

    def test_a_starter_override_still_wins(self):
        layers, _ = starter('biochar')
        roads = built_layer(layers['roads'])
        self.assertEqual(roads['label_color'], layers['roads']['label_color'])
        self.assertIn('line-opacity', roads['paint'])

    def test_every_starter_webmap_shows_user_location(self):
        for path in sorted(CONFIG.glob('*_starter.json')):
            _, assets = starter(path.name[:-len('_starter.json')])
            for asset_name, asset in assets.items():
                if asset.get('config_def') == 'webmap':
                    self.assertTrue(asset.get('show_user_location'), (path.name, asset_name))


class TestOneOffScript(unittest.TestCase):
    """The script copies the templates' values into an older atlas's own entries."""

    def source(self):
        props = {'name': 't', 'app_url': '/api',
                 'layers': {'roads': {'access': ['public'], 'geometry_type': 'linestring', 'color': [1, 2, 3]},
                            'creeks': {'access': ['public'], 'geometry_type': 'linestring'}},
                 'assets': {'public_roads': {'type': 'inlet', 'out_layer': 'roads', 'config_def': 'overture_roads'},
                            'webmap': {'type': 'outlet', 'config_def': 'webmap', 'in_layers': ['roads']}}}
        return json.dumps({'type': 'FeatureCollection',
                           'features': [{'type': 'Feature', 'properties': props, 'geometry': None}]}, indent=2)

    def props(self, text):
        return json.loads(text)['features'][0]['properties']

    def test_default_matches_the_templates(self):
        out = self.props(bands.apply(self.source()))
        for name in ('roads', 'creeks'):
            for key in ('vis', 'paint', 'label_minzoom'):
                self.assertEqual(out['layers'][name][key], LAYERS[f'{name}_banded'][key], (name, key))
        self.assertEqual(out['layers']['roads']['color'], [1, 2, 3])
        self.assertEqual(out['assets']['public_roads']['alterations'],
                         INLETS['overture_roads_banded']['alterations'])
        self.assertTrue(out['assets']['webmap']['show_user_location'])

    def test_secondary_is_major_changes_only_the_first_band(self):
        plain = self.props(bands.apply(self.source()))['layers']['roads']['paint']['line-opacity']
        major = self.props(bands.apply(self.source(), secondary_is_major=True))['layers']['roads']['paint']['line-opacity']
        self.assertNotEqual(plain[2], major[2])
        self.assertIn('secondary', json.dumps(major[2]))
        self.assertEqual(plain[3:], major[3:])
        # The template itself is untouched.
        self.assertNotIn('secondary', json.dumps(LAYERS['roads_banded']['paint']['line-opacity'][2]))


if __name__ == '__main__':
    unittest.main()
