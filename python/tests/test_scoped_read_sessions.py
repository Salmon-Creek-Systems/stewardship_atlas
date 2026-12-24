"""Every API read session hydrates only what it needs.

A read_session with no ``wanted=``/``inputs=`` downloads the whole atlas before
the handler runs. On the API Lambda that outlasts the 30 s limit for a large
atlas: scvfd's staging is ~600 MB, and the cutover's first email photo (2026-12-01)
timed out in the ingest route's config read. Kennedy (~60 MB) fit, so staging
never showed it.

Reads the source rather than importing webapp, which the bare local env can't.
"""
import ast
import unittest
from pathlib import Path

WEBAPP = Path(__file__).resolve().parent.parent / 'webapp.py'

# Handlers that really read every layer. Slow or failing on a large atlas; #250.
FULL_HYDRATE_OK = {'execute_sql_query', 'generate_sql_from_nl'}  # /sql_query, /sql_generate


def unscoped_read_sessions(tree):
    """Names of the functions holding a read_session(...) call with no scope."""
    found = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(fn):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == 'read_session'
                    and not any(k.arg in ('wanted', 'inputs') for k in node.keywords)):
                found.append(fn.name)
    return found


class TestScopedReadSessions(unittest.TestCase):

    def test_api_read_sessions_name_what_they_hydrate(self):
        tree = ast.parse(WEBAPP.read_text())
        unscoped = set(unscoped_read_sessions(tree)) - FULL_HYDRATE_OK
        self.assertEqual(unscoped, set(),
                         "read_session without wanted=/inputs= hydrates the whole atlas; "
                         "use _config_session() or asset_inputs.wanted(...)")

    def test_photo_ingest_reads_only_the_config(self):
        """webapp_ingest opens every session through atlas_config, which is scoped."""
        src = (WEBAPP.parent / 'webapp_ingest.py').read_text()
        self.assertEqual(src.count('open_session('), 1)
        self.assertIn('wanted=asset_inputs.wanted(asset_inputs.ALWAYS)', src)

    def test_the_check_sees_an_unscoped_call(self):
        tree = ast.parse("def h():\n    with read_session('a', 'p') as s: pass\n")
        self.assertEqual(unscoped_read_sessions(tree), ['h'])


if __name__ == '__main__':
    unittest.main()
