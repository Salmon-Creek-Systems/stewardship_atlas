"""Vector tiles: the vector_tiles outlet, in_outlets, and publish's tile rebuild.

tippecanoe itself runs only in the worker image, so the archive is built in
one test that skips where the binary is absent; everything around it (command
lines, which layers a map draws from tiles, config checks, what publish
rebuilds) is pure and tested here.
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PY = Path(__file__).parent.parent
sys.path.insert(0, str(PY))

import atlas_jobs  # noqa: E402
import atlas_job_runners  # noqa: E402
import config_checks  # noqa: E402
import delta_provenance  # noqa: E402
import map_style  # noqa: E402
import outlets_vector_tiles as vt  # noqa: E402

SHARED = config_checks.load_shared(PY.parent / 'configuration')


class TestLayerSettings(unittest.TestCase):
    def test_template_then_atlas_merge_key_by_key(self):
        outlet = {
            'config': {'default_layer_settings': {'*': {'maxzoom': 14},
                                                  'roads': {'minzoom': 8, 'attributes': ['class']}}},
            'layer_settings': {'roads': {'minzoom': 10}},
        }
        self.assertEqual(vt.layer_settings(outlet, 'roads'),
                         {'minzoom': 10, 'maxzoom': 14, 'attributes': ['class']})
        self.assertEqual(vt.layer_settings(outlet, 'other'), {'minzoom': 0, 'maxzoom': 14})

    def test_shared_template_defaults(self):
        template = config_checks.resolve_shared(SHARED['outlets'], 'vector_tiles', 'config_def')
        self.assertEqual(template['runs_on'], 'box')
        outlet = {'config': template}
        self.assertEqual(vt.layer_settings(outlet, 'buildings')['minzoom'], 13)
        self.assertTrue(vt.layer_settings(outlet, 'parcels')['shared_borders'])
        self.assertFalse(vt.layer_settings(outlet, 'parcels').get('drop_densest'))


class TestTippecanoeArgs(unittest.TestCase):
    def test_command_line(self):
        args = vt.tippecanoe_args('roads', Path('in.geojson'), Path('out.pmtiles'), {
            'minzoom': 8, 'maxzoom': 14, 'attributes': ['class', 'name'],
            'filter': ['==', 'class', 'primary'], 'drop_densest': True,
            'shared_borders': True, 'no_size_limit': True, 'simplification': 4})
        self.assertEqual(args[:9], ['tippecanoe', '--force', '--quiet', '-o', 'out.pmtiles',
                                    '-l', 'roads', '-Z', '8'])
        self.assertIn('-y', args)
        j = args[args.index('-j') + 1]
        self.assertEqual(json.loads(j), {'roads': ['==', 'class', 'primary']})
        for flag in ('--drop-densest-as-needed', '--detect-shared-borders',
                     '--no-feature-limit', '--no-tile-size-limit'):
            self.assertIn(flag, args)
        self.assertEqual(args[-1], 'in.geojson')

    def test_empty_attributes_keeps_none_and_absent_keeps_all(self):
        none = vt.tippecanoe_args('b', Path('i'), Path('o'), {'minzoom': 0, 'maxzoom': 14, 'attributes': []})
        self.assertIn('-X', none)
        every = vt.tippecanoe_args('b', Path('i'), Path('o'), {'minzoom': 0, 'maxzoom': 14})
        self.assertNotIn('-X', every)
        self.assertNotIn('-y', every)


@unittest.skipUnless(shutil.which('tippecanoe'), 'tippecanoe is only in the worker image')
class TestOutletBuildsArchives(unittest.TestCase):
    def test_builds_one_archive_per_layer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            layer_dir = root / 'demo' / 'staging' / 'layers' / 'roads'
            layer_dir.mkdir(parents=True)
            (layer_dir / 'roads.geojson').write_text(json.dumps({
                'type': 'FeatureCollection', 'features': [{
                    'type': 'Feature', 'properties': {'class': 'primary'},
                    'geometry': {'type': 'LineString', 'coordinates': [[-123.8, 40.0], [-123.7, 40.1]]}}]}))
            config = {'name': 'demo', 'data_root': str(root),
                      'assets': {'tiles': {'in_layers': ['roads', 'missing']}}}
            out = vt.outlet_vector_tiles(config, 'tiles')
            archive = out / 'roads.pmtiles'
            self.assertTrue(archive.exists())
            self.assertEqual(archive.read_bytes()[:7], b'PMTiles')
            self.assertFalse((out / 'missing.pmtiles').exists())


def webmap_assets():
    return {
        'tiles': {'config': {'fetch_type': 'vector_tiles', 'in_layers': ['roads', 'creeks']}},
        'webmap': {'config': {'fetch_type': 'webmap', 'in_layers': ['roads', 'creeks', 'photos'],
                              'in_outlets': ['tiles']}},
        'webedit': {'config': {'fetch_type': 'webedit', 'in_layers': ['roads']}},
    }


class TestTiledLayers(unittest.TestCase):
    def test_consumer_draws_covered_layers_from_tiles(self):
        assets = webmap_assets()
        self.assertEqual(map_style.tiled_layers(assets, 'webmap'), {'roads': 'tiles', 'creeks': 'tiles'})
        self.assertEqual(map_style.tiled_layers(assets, 'webedit'), {})

    def test_overlap_and_missing_input_raise(self):
        assets = webmap_assets()
        assets['tiles2'] = {'config': {'fetch_type': 'vector_tiles', 'in_layers': ['roads']}}
        assets['webmap']['config']['in_outlets'] = ['tiles', 'tiles2']
        with self.assertRaises(ValueError):
            map_style.tiled_layers(assets, 'webmap')
        assets['webmap']['config']['in_outlets'] = ['nope']
        with self.assertRaises(ValueError):
            map_style.tiled_layers(assets, 'webmap')

    def test_apply_tiles_switches_sources_and_sets_source_layer(self):
        sources = {'roads': {'type': 'geojson', 'data': '../../layers/roads/roads.geojson'},
                   'photos': {'type': 'geojson', 'data': '../../layers/photos/photos.geojson'},
                   'dem': {'type': 'raster', 'url': 'cog://x'}}
        layers = [{'id': 'roads-layer', 'source': 'roads'}, {'id': 'roads-label-layer', 'source': 'roads'},
                  {'id': 'photos-layer', 'source': 'photos'}]
        dynamic = [{'id': 'roads-icon', 'source': 'roads'}]
        switched = map_style.apply_tiles(sources, [layers, dynamic],
                                         {'roads': 'tiles', 'dem': 'tiles', 'absent': 'tiles'})
        self.assertEqual(switched, {'roads'})
        self.assertEqual(sources['roads'], {'type': 'vector', 'url': 'pmtiles://../tiles/roads.pmtiles'})
        self.assertEqual(sources['dem']['type'], 'raster')
        self.assertEqual([l.get('source-layer') for l in layers], ['roads', 'roads', None])
        self.assertEqual(dynamic[0]['source-layer'], 'roads')


def props(**webmap_overrides):
    webmap = {'config_def': 'webmap', 'in_layers': ['roads', 'notes'], 'in_outlets': ['tiles'],
              'access': ['public', 'internal', 'admin']}
    webmap.update(webmap_overrides)
    return {
        'layers': {'roads': {'access': ['public'], 'layer_def': 'roads'},
                   'notes': {'access': ['admin'], 'layer_def': 'roads'}},
        'assets': {
            'tiles': {'config_def': 'vector_tiles', 'in_layers': ['roads'],
                      'access': ['public', 'internal', 'admin']},
            'webmap': webmap,
        },
    }


class TestOutletInputChecks(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(config_checks.outlet_input_problems(props(), SHARED), [])

    def test_undefined_and_unreadable_inputs(self):
        p = props(in_outlets=['nope', 'webmap'])
        problems = config_checks.outlet_input_problems(p, SHARED)
        self.assertTrue(any("undefined 'nope'" in x for x in problems))
        self.assertTrue(any("a webmap outlet" in x for x in problems))

    def test_overlap(self):
        p = props(in_outlets=['tiles', 'tiles2'])
        p['assets']['tiles2'] = dict(p['assets']['tiles'])
        self.assertTrue(any('tiled by both' in x for x in config_checks.outlet_input_problems(p, SHARED)))

    def test_public_reader_needs_public_input(self):
        p = props()
        p['assets']['tiles']['access'] = ['internal', 'admin']
        self.assertTrue(any("reads non-public outlet 'tiles'" in x
                            for x in config_checks.outlet_input_problems(p, SHARED)))

    def test_public_tiles_need_public_layers(self):
        p = props()
        p['assets']['tiles']['in_layers'] = ['roads', 'notes']
        self.assertTrue(any("tiles non-public layer 'notes'" in x
                            for x in config_checks.outlet_input_problems(p, SHARED)))


class TestLayersChangedSince(unittest.TestCase):
    def test_reads_filename_times_of_applied_deltas(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for layer, name in [('roads', 'webedit__20261210_120000__create.geojson'),
                                ('creeks', 'nhd__20261201_120000__create.geojson'),
                                ('parcels', 'webedit__20261215_120000__create.geojson')]:
                work = root / layer / 'work'
                work.mkdir(parents=True)
                (work / name).write_text('{}')
            # pending (not applied) deltas don't count
            (root / 'creeks' / 'webedit__20261216_120000__create.geojson').write_text('{}')
            since = '2026-12-05_12-00-00'
            self.assertIsNotNone(delta_provenance.parse_version(since), 'version format drifted')
            self.assertEqual(delta_provenance.layers_changed_since(root, since, ['roads', 'creeks']), ['roads'])
            self.assertEqual(sorted(delta_provenance.layers_changed_since(root, None)),
                             ['creeks', 'parcels', 'roads'])


class TestPublish(unittest.TestCase):
    def test_route_sends_tiled_atlases_to_the_worker(self):
        job = {'kind': 'publish', 'params': {}}
        self.assertEqual(atlas_jobs.route({'assets': webmap_assets()}, job), 'box')
        plain = webmap_assets()
        del plain['tiles']
        self.assertEqual(atlas_jobs.route({'assets': plain}, job), 'lambda')

    def test_stale_outlets(self):
        config = {'assets': webmap_assets()}
        downstream = lambda layers: ['tiles'] if 'roads' in layers else []  # noqa: E731
        self.assertEqual(atlas_job_runners.stale_tiles_outlets(config, ['roads'], downstream, lambda n: True),
                         ['tiles'])
        self.assertEqual(atlas_job_runners.stale_tiles_outlets(config, [], downstream, lambda n: True), [])
        # never built: rebuilt whatever changed
        self.assertEqual(atlas_job_runners.stale_tiles_outlets(config, [], downstream, lambda n: False),
                         ['tiles'])



class TestWebmapJson(unittest.TestCase):
    """webmap_json with an in_outlets tiles input (needs outlets' heavy imports)."""

    def config(self, in_outlets):
        return {
            'name': 'demo', 'data_root': '/nonexistent', 'base_url': 'https://example.org/demo',
            'dataswale': {
                'bbox': {'west': -124, 'south': 40, 'east': -123, 'north': 41},
                'layers': [
                    {'name': 'roads', 'geometry_type': 'linestring', 'add_labels': True},
                    {'name': 'parcels', 'geometry_type': 'polygon'},
                ]},
            'assets': {
                'tiles': {'config': {'fetch_type': 'vector_tiles', 'in_layers': ['roads']}},
                'webmap': {'in_layers': ['roads', 'parcels'], 'in_outlets': in_outlets,
                           'config': {'fetch_type': 'webmap'}},
            },
        }

    def test_covered_layer_uses_tiles_and_the_rest_stay_geojson(self):
        try:
            import outlets
        except ImportError as exc:
            self.skipTest(f"outlets needs its dependencies: {exc}")
        style = outlets.webmap_json(self.config(['tiles']), 'webmap')['map_config']['style']
        self.assertEqual(style['sources']['roads'],
                         {'type': 'vector', 'url': 'pmtiles://../tiles/roads.pmtiles'})
        self.assertEqual(style['sources']['parcels']['type'], 'geojson')
        by_id = {l['id']: l for l in style['layers']}
        self.assertEqual(by_id['roads-layer']['source-layer'], 'roads')
        self.assertEqual(by_id['roads-label-layer']['source-layer'], 'roads')
        self.assertNotIn('source-layer', by_id['parcels-layer'])

        plain = outlets.webmap_json(self.config([]), 'webmap')['map_config']['style']
        self.assertEqual(plain['sources']['roads']['type'], 'geojson')

if __name__ == '__main__':
    unittest.main()
