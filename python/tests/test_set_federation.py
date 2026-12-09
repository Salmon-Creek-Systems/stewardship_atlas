"""atlas.set_federation: the console's Federate form edits a layer's
`federate` list in the source GeoJSON, and only that (#224)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

REPO_KENNEDY = Path(__file__).parent.parent.parent / 'configuration' / 'kennedy.geojson'


class TestSetFederation(unittest.TestCase):
    def setUp(self):
        try:
            import atlas
        except Exception as e:  # pragma: no cover - needs the full requirements
            self.skipTest(f"atlas not importable here: {e}")
        self.atlas = atlas
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        staging = Path(self.tmp.name) / 'kennedy' / 'staging'
        staging.mkdir(parents=True)
        self.path = staging / 'atlas.geojson'
        shutil.copy(REPO_KENNEDY, self.path)
        self.config = {'name': 'kennedy', 'data_root': self.tmp.name}
        self.layer = next(iter(self.layers()))

    def layers(self):
        return json.loads(self.path.read_text())['features'][0]['properties']['layers']

    def change(self, action, entry):
        return self.atlas.set_federation(self.config, self.layer, action, entry,
                                         rebuild=False)

    def test_add_then_remove(self):
        before = dict(self.layers()[self.layer])
        entry = {'atlas': 'scvfd', 'layer': 'watertanks',
                 'alterations': {'canonicalize': [{'from': ['gallons'], 'to': 'capacity'}]}}
        self.assertEqual(self.change('add', entry), [entry])
        self.assertEqual(self.layers()[self.layer]['federate'], [entry])

        self.assertEqual(self.change('remove', {'atlas': 'scvfd', 'layer': 'watertanks'}), [])
        # The last source removed takes the key with it: the entry is as it was.
        self.assertEqual(self.layers()[self.layer], before)

    def test_other_layers_are_untouched(self):
        others = {k: v for k, v in self.layers().items() if k != self.layer}
        self.change('add', {'atlas': 'scvfd', 'layer': 'roads'})
        self.assertEqual({k: v for k, v in self.layers().items() if k != self.layer}, others)

    def test_an_unknown_layer_is_refused(self):
        with self.assertRaises(ValueError):
            self.atlas.set_federation(self.config, 'no_such_layer', 'add',
                                      {'atlas': 'scvfd', 'layer': 'roads'}, rebuild=False)

    def test_a_no_op_remove_does_not_rewrite_the_file(self):
        mtime = self.path.stat().st_mtime_ns
        self.change('remove', {'atlas': 'scvfd', 'layer': 'roads'})
        self.assertEqual(self.path.stat().st_mtime_ns, mtime)


class TestRebuildUsesTheSessionWorkspace(unittest.TestCase):
    """Every console layer action rebuilds atlas_config.json from the source
    GeoJSON, whose `data_root` still names the box (`/root/swales_dev`). In a
    session that path is unreachable (PermissionError on Lambda), so the
    rebuild must write to the session's workspace: `config['data_root']`."""

    def setUp(self):
        try:
            import atlas
            import versioning
        except Exception as e:  # pragma: no cover - needs the full requirements
            self.skipTest(f"atlas not importable here: {e}")
        self.atlas = atlas
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        # The box path, made unreadable the way /root is on Lambda.
        blocked = root / 'blocked'
        blocked.mkdir()
        os.chmod(blocked, 0)
        self.addCleanup(os.chmod, blocked, 0o700)
        self.staging = root / 'ws' / 'kennedy' / 'staging'
        self.staging.mkdir(parents=True)
        gj = json.loads(REPO_KENNEDY.read_text())
        gj['features'][0]['properties']['data_root'] = str(blocked / 'swales_dev')
        (self.staging / 'atlas.geojson').write_text(json.dumps(gj))
        self.layer = next(iter(gj['features'][0]['properties']['layers']))
        self.config = {'name': 'kennedy', 'data_root': str(root / 'ws')}
        # The rebuild asks S3 for published versions; keep the test offline.
        original = versioning.published_versions
        versioning.published_versions = lambda *a, **k: []
        self.addCleanup(setattr, versioning, 'published_versions', original)

    def test_set_federation_rebuilds_into_the_workspace(self):
        self.atlas.set_federation(self.config, self.layer, 'add',
                                  {'atlas': 'scvfd', 'layer': 'roads'})
        built = json.loads((self.staging / 'atlas_config.json').read_text())
        self.assertEqual(built['data_root'], self.config['data_root'])
        layer = next(l for l in built['dataswale']['layers'] if l['name'] == self.layer)
        self.assertEqual(layer['federate'], [{'atlas': 'scvfd', 'layer': 'roads'}])


class TestEveryRebuildPassesDataRoot(unittest.TestCase):
    """The same omission was in five console actions at once (copy, edit,
    set_federation, delete, add). Read the source rather than run all five."""

    def test_every_call_in_atlas_py_passes_data_root(self):
        import re
        source = (Path(__file__).parent.parent / 'atlas.py').read_text()
        calls = re.findall(r'build_atlas_from_geojson\(([^)]*)\)', source)
        calls = [c for c in calls if 'geojson_path' in c and 'config_only=True' in c]
        self.assertEqual(len(calls), 5, calls)
        for call in calls:
            self.assertIn('data_root=', call, call)


if __name__ == '__main__':
    unittest.main()
