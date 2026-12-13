"""Viewfinder: sight lines from the 3D view drawn on the 2D web map.

The 2D half (templates/js/viewfinder.js) is run in node against a stub page:
its ?vf= parsing must refuse anything malformed, and the ray geometry must
point where the bearing says. The 3D half is checked for its wiring in the
generated page.
"""
import base64
import importlib
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = ROOT / 'templates' / 'js' / 'viewfinder.js'

HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const [script, search, calls] = process.argv.slice(1);
const window = { location: { search, pathname: '/a/staging/outlets/webmap/' } };
const ctx = {
  window, URLSearchParams, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'),
  document: { getElementById: () => null },
  history: { replaceState() {} }, LEGEND_TARGETS: {},
  map: { loaded: () => false, on() {}, once() {} },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(script, 'utf8'), ctx);
const vf = window.viewfinder;
const out = { param: window.viewfinderParam };
for (const [name, args] of JSON.parse(calls)) out[name + JSON.stringify(args)] = vf[name](...args);
process.stdout.write(JSON.stringify(out));
"""


def b64(obj):
    return base64.b64encode(json.dumps(obj).encode()).decode()


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
class TestSightLinesOnTheMap(unittest.TestCase):
    def run_js(self, search='', calls=()):
        r = subprocess.run(['node', '-e', HARNESS, str(SCRIPT), search, json.dumps(list(calls))],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_parses_good_sight_lines(self):
        vf = b64({'o': [40.1, -123.7], 'y': [[45, 3000], [270.5, 800]]})
        out = self.run_js('?vf=' + vf, [('parseSightLines', [vf])])
        self.assertEqual(out['param'], vf)
        self.assertEqual(list(out.values())[1], {'lat': 40.1, 'lng': -123.7, 'rays': [[45, 3000], [270.5, 800]]})

    def test_a_plus_turned_into_a_space_still_parses(self):
        vf = next(v for v in (b64({'o': [40.1, -123.7], 'y': [[45, 3000]], 'x': chr(c) * 3}) for c in range(33, 127)) if '+' in v)
        out = self.run_js('', [('parseSightLines', [vf.replace('+', ' ')])])
        self.assertIsNotNone(list(out.values())[1])

    def test_refuses_malformed_input(self):
        bad = ['not base64!', b64({'o': [91, 0], 'y': [[1, 2]]}), b64({'o': [40, -123], 'y': []}),
               b64({'o': [40, -123], 'y': [['x', 2], [1]]}), b64({'y': [[1, 2]]}), b64([1, 2])]
        out = self.run_js('?vf=' + bad[1], [('parseSightLines', [b]) for b in bad])
        self.assertIsNone(out['param'])
        for b in bad:
            self.assertIsNone(out['parseSightLines' + json.dumps([b], separators=(',', ':'))], b)

    def test_rays_point_along_their_bearing(self):
        calls = [('destination', [-123.7, 40.1, b, 10000]) for b in (0, 90, 180, 270)]
        out = self.run_js('', calls)
        north, east, south, west = list(out.values())[1:]
        self.assertAlmostEqual(north[0], -123.7, places=6)
        self.assertAlmostEqual(north[1] - 40.1, 10000 / 111195, places=3)
        self.assertGreater(east[0], -123.7)
        self.assertAlmostEqual(east[1], 40.1, places=3)
        self.assertLess(south[1], 40.1)
        self.assertLess(west[0], -123.7)

    def test_features(self):
        s = {'lat': 40.1, 'lng': -123.7, 'rays': [[90, 1000]]}
        fc = list(self.run_js('', [('sightLineFeatures', [s])]).values())[1]
        kinds = [f['properties']['kind'] for f in fc['features']]
        self.assertEqual(kinds, ['observer', 'ray', 'target'])
        ray = fc['features'][1]['geometry']['coordinates']
        self.assertEqual(ray[0], [-123.7, 40.1])
        self.assertGreater(ray[1][0], -123.2)   # 50 km east


class TestThreeDPage(unittest.TestCase):
    def test_viewfinder_is_wired_into_the_3d_view(self):
        dview = importlib.import_module('3dview')
        cfg = {'name': 'a', 'dataswale': {'bbox': {'west': -124, 'south': 40, 'east': -123.9, 'north': 40.1},
                                          'layers': []}, 'assets': {}}
        html = dview.generate_3d_terrain_html(cfg)
        for needle in ('class="panel viewfinder-panel"', 'id="vf-2d"', 'function initViewfinder',
                       'initViewfinder(st)', 'viewfinderShareState()', '../webmap/?s=',
                       'help/viewfinder.html'):
            self.assertIn(needle, html)
        # The f-string must not have doubled the JS/CSS braces.
        self.assertNotIn('{{', html[html.index('function initViewfinder'):])


class TestWebmapPage(unittest.TestCase):
    def test_map_page_loads_viewfinder_and_ids_the_3d_link(self):
        page = (ROOT / 'templates' / 'map.html').read_text()
        self.assertIn('id="three-d-link"', page)
        self.assertLess(page.index('js/webmap.js'), page.index('js/viewfinder.js'))
