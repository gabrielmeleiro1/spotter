import logging
import os
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from . import pipeline, stt
from .config import ROOT, settings
from .db.database import get_session, init_db
from .db.models import LoggedSet, User
from .db.models import Session as WorkoutSession
from .exercises.matcher import by_id, exercises, name_of
from .llm import client as llm
from .llm.explainer import explain
from .planner.rules import RULES, next_session
from .schemas import LogResult, PlanSuggestion, SessionIn, SetEntry, SetIn, TextIn, UserIn

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("spotter")


def _warm_up_whisper() -> None:
    try:
        from .stt.whisper_local import warm_up

        warm_up()
        log.info("Whisper ready")
    except Exception as e:
        log.warning("Whisper not loaded: %s", e)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    if settings.stt_backend == "local" and stt.available() and os.getenv("SPOTTER_NO_WARMUP") != "1":
        threading.Thread(target=_warm_up_whisper, daemon=True).start()
    yield


app = FastAPI(title="Spotter", lifespan=lifespan)


# ---------- status & reference data ----------

@app.get("/api/health")
def health():
    return {
        "stt": {"backend": settings.stt_backend, "model": settings.whisper_model, "ok": stt.available()},
        "llm": {"backend": settings.llm_backend, "model": settings.llm_model, "ok": llm.available()},
        "exercises": len(exercises()),
    }


@app.get("/api/exercises")
def list_exercises():
    return exercises()


@app.get("/api/rules")
def list_rules():
    return RULES


# ---------- users & sessions (one user per lifter / study participant) ----------

@app.get("/api/users")
def list_users(db: Session = Depends(get_session)):
    return db.exec(select(User).order_by(User.name)).all()


@app.post("/api/users")
def create_user(body: UserIn, db: Session = Depends(get_session)):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "name required")
    existing = db.exec(select(User).where(User.name == name)).first()
    if existing:
        return existing
    user = User(name=name, unit=body.unit if body.unit in ("kg", "lb") else "kg")
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return db.exec(select(User).where(User.name == name)).first()
    db.refresh(user)
    return user


def _user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "user not found")
    return user


@app.post("/api/sessions")
def start_session(body: SessionIn, db: Session = Depends(get_session)):
    _user(db, body.user_id)
    s = WorkoutSession(user_id=body.user_id, mode=body.mode if body.mode in ("voice", "manual") else "voice")
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


# ---------- logging: voice -> parsed card ----------

@app.post("/api/log/audio", response_model=LogResult)
def log_audio(file: UploadFile):
    """Phone uploads a recorded clip; returns the parsed set for the confirm card."""
    suffix = Path(file.filename or "a.webm").suffix or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(file.file.read())
    try:
        result = pipeline.from_audio(f.name)
    except ValueError as e:
        raise HTTPException(422, f"Couldn't understand that set: {e}")
    finally:
        os.unlink(f.name)
    if not result.transcript:
        raise HTTPException(422, "No speech heard. Hold the button while you talk.")
    return result


@app.post("/api/log/text", response_model=LogResult)
def log_text(body: TextIn):
    """Typed fallback / testing without a mic."""
    if not body.text.strip():
        raise HTTPException(400, "text required")
    try:
        return pipeline.from_text(body.text)
    except ValueError as e:
        raise HTTPException(422, f"Couldn't understand that set: {e}")


# ---------- sets & plans ----------

def _history(db: Session, user_id: int, exercise_id: str, limit: int = 5) -> tuple[list[SetEntry], list[LoggedSet]]:
    rows = db.exec(
        select(LoggedSet).where(LoggedSet.user_id == user_id, LoggedSet.exercise_id == exercise_id)
        .order_by(LoggedSet.created_at.desc(), LoggedSet.id.desc()).limit(limit)
    ).all()
    return [SetEntry(exercise=r.exercise_spoken, sets=r.sets, reps=r.reps, weight=r.weight, unit=r.unit,
                     rpe=r.rpe, notes=r.notes) for r in rows], rows


def _plan(db: Session, user_id: int, exercise_id: str) -> PlanSuggestion | None:
    history, rows = _history(db, user_id, exercise_id)
    if not history:
        return None
    suggestion = next_session(exercise_id, history)
    suggestion.exercise_name = name_of(exercise_id)
    suggestion.explanation, suggestion.explained_by = explain(suggestion, cache_key=(rows[0].id, suggestion.rule))
    return suggestion


@app.post("/api/sets")
def save_set(body: SetIn, db: Session = Depends(get_session)):
    """Called after the user confirms (or edits) the card. Returns the saved set and the next-session plan."""
    _user(db, body.user_id)
    if body.exercise_id and body.exercise_id not in by_id():
        raise HTTPException(400, "unknown exercise_id")
    item = LoggedSet(**body.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    plan = _plan(db, body.user_id, item.exercise_id) if item.exercise_id else None
    return {"set": item, "plan": plan}


@app.delete("/api/sets/{set_id}")
def delete_set(set_id: int, db: Session = Depends(get_session)):
    item = db.get(LoggedSet, set_id)
    if not item:
        raise HTTPException(404, "set not found")
    db.delete(item)
    db.commit()
    return {"ok": True}


@app.get("/api/users/{user_id}/sets")
def list_sets(user_id: int, limit: int = 100, db: Session = Depends(get_session)):
    _user(db, user_id)
    return db.exec(
        select(LoggedSet).where(LoggedSet.user_id == user_id)
        .order_by(LoggedSet.created_at.desc(), LoggedSet.id.desc()).limit(limit)
    ).all()


@app.get("/api/users/{user_id}/plan")
def user_plan(user_id: int, db: Session = Depends(get_session)):
    """The individual plan: next session for every lift this user has logged, most recent first."""
    _user(db, user_id)
    ids = db.exec(
        select(LoggedSet.exercise_id, func.max(LoggedSet.created_at).label("last"))
        .where(LoggedSet.user_id == user_id, LoggedSet.exercise_id.is_not(None))
        .group_by(LoggedSet.exercise_id).order_by(func.max(LoggedSet.created_at).desc())
    ).all()
    return [p for ex_id, _ in ids if (p := _plan(db, user_id, ex_id))]


@app.get("/api/users/{user_id}/plan/{exercise_id}", response_model=PlanSuggestion)
def plan_one(user_id: int, exercise_id: str, db: Session = Depends(get_session)):
    _user(db, user_id)
    plan = _plan(db, user_id, exercise_id)
    if not plan:
        raise HTTPException(404, "no sets logged for this exercise yet")
    return plan


@app.get("/api/users/{user_id}/stats")
def user_stats(user_id: int, db: Session = Depends(get_session)):
    """Numbers for the 'You' page and, later, the voice-vs-manual comparison."""
    user = _user(db, user_id)
    rows = db.exec(select(LoggedSet).where(LoggedSet.user_id == user_id).order_by(LoggedSet.created_at)).all()

    by_mode: dict[str, dict] = {}
    for mode in ("voice", "manual"):
        r = [x for x in rows if x.mode == mode]
        times = [x.log_seconds for x in r if x.log_seconds]
        by_mode[mode] = {
            "entries": len(r),
            "avg_log_seconds": round(sum(times) / len(times), 1) if times else None,
            "edited_rate": round(sum(x.edited_by_user for x in r) / len(r), 2) if r else None,
        }

    progress: dict[str, list] = {}
    for x in rows:
        if x.exercise_id:
            progress.setdefault(x.exercise_id, []).append(
                {"date": x.created_at.isoformat(), "weight": x.weight, "reps": x.reps, "sets": x.sets, "rpe": x.rpe})

    days = {x.created_at.date() for x in rows}
    return {
        "user": user,
        "entries": len(rows),
        "total_sets": sum(x.sets for x in rows),
        "training_days": len(days),
        "volume": round(sum((x.weight or 0) * x.sets * x.reps for x in rows)),
        "by_mode": by_mode,
        "progress": progress,
    }


# Serve the phone UI last so /api routes win.
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
