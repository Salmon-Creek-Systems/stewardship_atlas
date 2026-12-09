"""atlas.set_federation: the console's Federate form edits a layer's
`federate` list in the source GeoJSON, and only that (#224)."""
import json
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


if __name__ == '__main__':
    unittest.main()
