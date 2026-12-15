"""SQLite engine and per-request sessions."""
from sqlmodel import Session, SQLModel, create_engine

from ..config import DB_PATH

# check_same_thread=False: FastAPI may run a request on a different thread than the one that opened the connection.
engine = create_engine(f"sqlite:///{DB_PATH.as_posix()}", connect_args={"check_same_thread": False})


def init_db() -> None:
    """Create any missing tables. New tables (e.g. planoffer) appear in older databases this way too."""
    from . import models  # noqa: F401  (register tables)

    SQLModel.metadata.create_all(engine)


def get_session():
    """FastAPI dependency: one DB session per request, closed afterwards."""
    with Session(engine) as s:
        yield s
