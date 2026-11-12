from datetime import datetime

from sqlmodel import Field, SQLModel


class Session(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    user_id: str
    started_at: datetime = Field(default_factory=datetime.utcnow)
    mode: str = "voice"  # voice | manual (for the user study)


class LoggedSet(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="session.id")
    exercise_id: str | None = None
    exercise_spoken: str
    sets: int
    reps: int
    weight: float | None = None
    unit: str = "kg"
    rpe: float | None = None
    notes: str | None = None
    transcript: str | None = None
    edited_by_user: bool = False  # did the user correct the parse?
    log_seconds: float | None = None  # time to log, for evaluation
    created_at: datetime = Field(default_factory=datetime.utcnow)
