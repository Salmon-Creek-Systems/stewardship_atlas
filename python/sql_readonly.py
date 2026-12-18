"""Run a member's SQL against an atlas database, unable to reach anything else.

`/sql_query` runs SQL a member typed, unchanged. Nothing polices the query
text; the connection does:

* **read-only** — DuckDB itself refuses INSERT, UPDATE, CREATE, DROP... Writes
  would bypass deltas, and the database is only the `sqldb` outlet's copy of
  the layers anyway (documents/development/versions_and_access_design.md).
* **external access off** — no reading other files (`read_text`,
  `read_csv('/proc/self/environ')`, which would expose the Lambda's AWS keys),
  no ATTACH of another database, no extension installs, no network.
* **configuration locked** — the query can't SET either of those back.
* **bounded** — memory and threads, so a runaway query stays cheap.

Spatial is loaded before external access goes off, because loading an
extension counts as external access.

Import-light (duckdb only), so it is tested without the API image.
"""
import duckdb

MEMORY_LIMIT = '1GB'
THREADS = 2


def connect(db_path: str):
    """A read-only, locked-down connection to `db_path`."""
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        conn.execute("INSTALL spatial; LOAD spatial;")
        conn.execute(f"SET memory_limit = '{MEMORY_LIMIT}'")
        conn.execute(f"SET threads = {THREADS}")
        conn.execute("SET enable_external_access = false")
        conn.execute("SET lock_configuration = true")
    except Exception:
        conn.close()
        raise
    return conn


def run(db_path: str, query: str) -> list:
    """Rows of `query` against `db_path`, through `connect`."""
    with connect(db_path) as conn:
        return conn.execute(query).fetchall()
