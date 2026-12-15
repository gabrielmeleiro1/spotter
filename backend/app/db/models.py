"""Database tables. All timestamps are stored in UTC."""
from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(SQLModel, table=True):
    """One lifter. Logs and progression plans are per user."""
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    unit: str = "kg"
    created_at: datetime = Field(default_factory=_now)


class Session(SQLModel, table=True):
    """One workout, logged in voice or manual mode.

    Not to be confused with sqlmodel.Session (a DB session); main.py imports this as WorkoutSession.
    """
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    started_at: datetime = Field(default_factory=_now)
    mode: str = "voice"  # voice | manual


class LoggedSet(SQLModel, table=True):
    """One confirmed log entry (e.g. 4x5 squat at 80 kg) plus how it was logged, for the evaluation."""
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    session_id: int | None = Field(default=None, foreign_key="session.id")
    mode: str = "voice"  # voice | manual
    exercise_id: str | None = Field(default=None, index=True)  # None when the name matched no exercise
    exercise_spoken: str  # the name as said or typed, before matching
    sets: int
    reps: int
    weight: float | None = None
    unit: str = "kg"
    rpe: float | None = None
    notes: str | None = None
    transcript: str | None = None  # Whisper output (voice mode only)
    parser: str | None = None  # llm | rules | manual
    edited_by_user: bool = False  # did the user correct the parse?
    log_seconds: float | None = None  # time to log, for evaluation
    created_at: datetime = Field(default_factory=_now)


class CustomExercise(SQLModel, table=True):
    """A lift the user added. Kept in SQLite, not in data/exercises/exercises.json, so the built-in list
    (which the evaluation uses) never changes."""
    id: str = Field(primary_key=True)
    name: str = Field(index=True)
    aliases_json: str = "[]"
    equipment: str = "barbell"
    primary_muscles_json: str = "[]"
    bodyweight: bool = False
    created_at: datetime = Field(default_factory=_now)


class SetDetail(SQLModel, table=True):
    """Reps of each set, when they were not all the same (e.g. 5, 5, 5, 4 for a 4x5).
    Kept in its own table so existing databases need no migration: init_db creates it if missing."""
    logged_set_id: int = Field(foreign_key="loggedset.id", primary_key=True)
    reps_json: str  # one number per set, in order


class PlanOfferRow(SQLModel, table=True):
    """Plan options shown to a lifter for one lift's next session, and their answer. This is the data for the
    user evaluation: how often people pick the generated plan (and which kind) versus decline it.
    A new table, so init_db's create_all adds it to older databases without a migration."""
    __tablename__ = "planoffer"
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    exercise_id: str = Field(index=True)
    based_on_set_id: int | None = Field(default=None, index=True)  # newest logged set of the lift; None once deleted
    options_json: str  # list of PlanOption, exactly as shown
    generated_by: str = "rules"  # qwen | rules
    decision: str = "pending"  # pending | accepted | declined
    chosen_key: str | None = None
    chosen_source: str | None = None  # qwen | rules, copied from the chosen option for easy counting
    created_at: datetime = Field(default_factory=_now)
    decided_at: datetime | None = None


class WorkoutPlan(SQLModel, table=True):
    """A finished workout and the full plan for the next one, saved to the lifter's account when they end it.
    The summary is stored as JSON (a WorkoutSummary) so the plan reads back exactly as it was shown."""
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    session_ids_json: str = "[]"  # sorted session ids; ending the same workout again replaces this row
    summary_json: str
    created_at: datetime = Field(default_factory=_now)
