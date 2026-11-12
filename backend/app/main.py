import tempfile
from pathlib import Path

from fastapi import Depends, FastAPI, UploadFile
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select

from . import pipeline
from .db.database import get_session, init_db
from .db.models import LoggedSet
from .llm.explainer import explain
from .planner.rules import next_session
from .schemas import LogResult, PlanSuggestion, SetEntry

app = FastAPI(title="Spotter")


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.post("/api/log/audio", response_model=LogResult)
async def log_audio(file: UploadFile):
    """Phone uploads a recorded clip; returns the parsed set for the confirm card."""
    with tempfile.NamedTemporaryFile(suffix=Path(file.filename or "a.webm").suffix, delete=False) as f:
        f.write(await file.read())
    return pipeline.from_audio(f.name)


@app.post("/api/log/text", response_model=LogResult)
def log_text(text: str):
    """Typed fallback / testing without a mic."""
    return pipeline.from_text(text)


@app.post("/api/sets")
def save_set(item: LoggedSet, db: Session = Depends(get_session)):
    """Called after the user confirms (or edits) the card."""
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@app.get("/api/sets")
def list_sets(db: Session = Depends(get_session)):
    return db.exec(select(LoggedSet).order_by(LoggedSet.created_at.desc())).all()


@app.get("/api/plan/{exercise_id}", response_model=PlanSuggestion)
def plan(exercise_id: str, db: Session = Depends(get_session)):
    last = db.exec(
        select(LoggedSet).where(LoggedSet.exercise_id == exercise_id).order_by(LoggedSet.created_at.desc())
    ).first()
    entry = SetEntry(exercise=last.exercise_spoken, sets=last.sets, reps=last.reps,
                     weight=last.weight, unit=last.unit, rpe=last.rpe, notes=last.notes)
    suggestion = next_session(exercise_id, entry)
    suggestion.explanation = explain(entry.model_dump(), suggestion)
    return suggestion


# Serve the phone UI last so /api routes win.
app.mount("/", StaticFiles(directory="frontend", html=True), name="frontend")
