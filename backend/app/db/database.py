"""SQLite engine, per-request sessions, and schema migrations."""
from collections.abc import Callable

from sqlalchemy.engine import Connection
from sqlmodel import Session, SQLModel, create_engine

from ..config import DB_PATH

# check_same_thread=False: FastAPI may run a request on a different thread than the one that opened the connection.
engine = create_engine(f"sqlite:///{DB_PATH.as_posix()}", connect_args={"check_same_thread": False})


# ---------- migrations ----------
# create_all only adds missing tables; it never changes a table that already exists. A migration changes an
# existing table (e.g. adds a column) so databases made by an older version keep working. Each one runs once,
# in order, and is recorded in schema_version. Append new migrations at the end; never edit or reorder old ones.
# Steps must be safe on a fresh database too, where create_all has already built the table from the model.

def has_column(conn: Connection, table: str, column: str) -> bool:
    return any(row[1] == column for row in conn.exec_driver_sql(f"PRAGMA table_info({table})"))


def add_column(conn: Connection, table: str, column: str, ddl: str) -> None:
    """ALTER TABLE ... ADD COLUMN, skipped when the column is already there."""
    if not has_column(conn, table, column):
        conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


MIGRATIONS: list[tuple[int, str, Callable[[Connection], None]]] = [
    (1, "user.pin_hash for lifter PINs", lambda c: add_column(c, "user", "pin_hash", "VARCHAR")),
]


def migrate(conn: Connection) -> list[int]:
    """Run the migrations this database has not had yet. Returns the versions applied."""
    conn.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)")
    done = {row[0] for row in conn.exec_driver_sql("SELECT version FROM schema_version")}
    applied = []
    for version, name, step in MIGRATIONS:
        if version in done:
            continue
        step(conn)
        conn.exec_driver_sql("INSERT INTO schema_version VALUES (?, ?, datetime('now'))", (version, name))
        applied.append(version)
    return applied


def init_db() -> None:
    """Create missing tables, then run any pending migrations, in one transaction."""
    from . import models  # noqa: F401  (register tables)

    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        migrate(conn)


def get_session():
    """FastAPI dependency: one DB session per request, closed afterwards."""
    with Session(engine) as s:
        yield s
