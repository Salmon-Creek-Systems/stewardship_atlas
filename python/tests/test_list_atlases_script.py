"""scripts/list_atlases.py: bare atlas names on stdout, and nothing else."""
import contextlib
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import config_checks  # noqa: E402
from fake_s3 import FakeS3  # noqa: E402

spec = importlib.util.spec_from_file_location(
    'list_atlases_script', HERE.parent.parent / 'scripts' / 'list_atlases.py')
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

PRIV, OUT = 'scs-atlas-private-staging', 'scs-atlas-outlets-staging'


class TestListAtlasesScript(unittest.TestCase):
    def setUp(self):
        self.s3 = FakeS3()
        for key in ('zz_new/staging/atlas.geojson',      # active ones don't sort first here
                    'kennedy/staging/atlas.geojson',
                    'aa_new/staging/atlas.geojson',      # never published
                    'creating/jobs/1.json',              # create job still running
                    'shared/thing.json'):                # not an atlas
            self.s3.put_object(Bucket=PRIV, Key=key, Body=b'{}')
        for name in ('kennedy', 'zz_new'):
            self.s3.put_object(Bucket=OUT, Key=f'{name}/current.json',
                               Body=json.dumps({'version': 'v1'}).encode())

    def test_every_atlas_sorted_by_name(self):
        self.assertEqual(script.atlas_names(self.s3, 'staging'), ['aa_new', 'kennedy', 'zz_new'])

    def test_published_only(self):
        self.assertEqual(script.atlas_names(self.s3, 'staging', published=True),
                         ['kennedy', 'zz_new'])

    def test_active_prints_one_name_per_line(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            script.main(['--active'])
        self.assertEqual(out.getvalue().splitlines(), sorted(config_checks.ACTIVE_ATLASES))


if __name__ == '__main__':
    unittest.main()
