from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(SQLModel, table=True):
    """One lifter (or one study participant, e.g. 'P03'). Plans are per user."""
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    unit: str = "kg"
    created_at: datetime = Field(default_factory=_now)


class Session(SQLModel, table=True):
    """One workout, logged in one mode (voice or manual) for the user study."""
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    started_at: datetime = Field(default_factory=_now)
    mode: str = "voice"  # voice | manual


class LoggedSet(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    session_id: int | None = Field(default=None, foreign_key="session.id")
    mode: str = "voice"  # voice | manual
    exercise_id: str | None = Field(default=None, index=True)
    exercise_spoken: str
    sets: int
    reps: int
    weight: float | None = None
    unit: str = "kg"
    rpe: float | None = None
    notes: str | None = None
    transcript: str | None = None
    parser: str | None = None  # llm | rules | manual
    edited_by_user: bool = False  # did the user correct the parse?
    log_seconds: float | None = None  # time to log, for evaluation
    created_at: datetime = Field(default_factory=_now)
