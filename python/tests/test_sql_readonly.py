"""sql_readonly: a member's query reads the atlas database and nothing else."""
import os
import sys

import pytest

duckdb = pytest.importorskip('duckdb')
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import sql_readonly  # noqa: E402


def _spatial_available():
    try:
        with duckdb.connect() as conn:
            conn.execute("INSTALL spatial; LOAD spatial;")
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _spatial_available(),
                                reason="DuckDB spatial extension not installable here")


@pytest.fixture
def db(tmp_path):
    path = tmp_path / 'atlas.db'
    with duckdb.connect(str(path)) as conn:
        conn.execute("CREATE TABLE roads (name VARCHAR, miles DOUBLE)")
        conn.execute("INSERT INTO roads VALUES ('Fish Rock', 3.5), ('Ten Mile', 9.0)")
    other = tmp_path / 'other.db'
    with duckdb.connect(str(other)) as conn:
        conn.execute("CREATE TABLE secrets (x INTEGER)")
    secret_file = tmp_path / 'secret.txt'
    secret_file.write_text('AWS_SECRET_ACCESS_KEY=nope')
    return path, other, secret_file


def test_reads_work(db):
    path, _, _ = db
    rows = sql_readonly.run(str(path), "SELECT name FROM roads ORDER BY miles")
    assert rows == [('Fish Rock',), ('Ten Mile',)]


def test_spatial_functions_work(db):
    path, _, _ = db
    rows = sql_readonly.run(str(path), "SELECT ST_AsText(ST_Point(1, 2))")
    assert rows == [('POINT (1 2)',)]


@pytest.mark.parametrize('query', [
    "INSERT INTO roads VALUES ('New', 1.0)",
    "UPDATE roads SET miles = 0",
    "DELETE FROM roads",
    "DROP TABLE roads",
    "CREATE TABLE t (x INTEGER)",
])
def test_writes_refused(db, query):
    path, _, _ = db
    with pytest.raises(duckdb.Error):
        sql_readonly.run(str(path), query)
    # And the table is untouched.
    assert sql_readonly.run(str(path), "SELECT count(*) FROM roads") == [(2,)]


def test_other_files_refused(db):
    path, _, secret_file = db
    for query in (f"SELECT * FROM read_text('{secret_file}')",
                  f"SELECT * FROM read_csv('{secret_file}')"):
        with pytest.raises(duckdb.Error):
            sql_readonly.run(str(path), query)


def test_attach_refused(db):
    path, other, _ = db
    with pytest.raises(duckdb.Error):
        sql_readonly.run(str(path), f"ATTACH '{other}' AS o")


def test_settings_locked(db):
    path, _, _ = db
    with pytest.raises(duckdb.Error):
        sql_readonly.run(str(path), "SET enable_external_access = true")
