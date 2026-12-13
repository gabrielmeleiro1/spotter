"""Schema migrations: run once, in order, and work on both old and fresh databases."""
from sqlmodel import create_engine

from backend.app.db import database


def test_migrations_run_once_and_skip_existing_columns(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE thing (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO thing VALUES (1)")

    calls = []

    def add_colour(conn):
        calls.append(1)
        database.add_column(conn, "thing", "colour", "TEXT DEFAULT 'red'")

    monkeypatch.setattr(database, "MIGRATIONS", [(1, "add colour", add_colour)])
    with eng.begin() as conn:
        assert database.migrate(conn) == [1]
        assert database.has_column(conn, "thing", "colour")
        assert conn.exec_driver_sql("SELECT colour FROM thing").scalar() == "red"  # old rows get the default
    with eng.begin() as conn:
        assert database.migrate(conn) == []  # already applied
    assert calls == [1]

    database.add_column(eng.connect(), "thing", "colour", "TEXT")  # existing column: no error


def test_init_db_on_fresh_database(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{(tmp_path / 'f.db').as_posix()}")
    monkeypatch.setattr(database, "engine", eng)
    database.init_db()
    database.init_db()  # a second start-up changes nothing
    with eng.connect() as conn:
        versions = [r[0] for r in conn.exec_driver_sql("SELECT version FROM schema_version ORDER BY version")]
    assert versions == [v for v, _, _ in database.MIGRATIONS]
