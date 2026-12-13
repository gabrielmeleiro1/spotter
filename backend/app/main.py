"""FastAPI app: JSON API under /api plus the static phone UI from frontend/."""
import json
import logging
import os
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, func, select

from . import auth, pipeline, stt
from .config import FRONTEND_DIR, LLM_MODEL, WHISPER_MODEL
from .db.database import get_session, init_db
from .db.models import AuthToken, CustomExercise, LoggedSet, SetDetail, User, WorkoutPlan
from .db.models import Session as WorkoutSession
from .exercises.matcher import by_id, exercises, invalidate_cache, name_of, slug_id
from .llm import client as llm
from .llm.explainer import explain
from .planner import records, workout
from .planner.rules import next_session
from .schemas import (ExerciseIn, LoginIn, LogResult, PinChangeIn, PlanSuggestion, SessionIn, SetEntry, SetIn, UserIn,
                      UserOut, WorkoutEndIn, WorkoutSummary)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("spotter")


def _warm_up_whisper() -> None:
    """Load Whisper in the background so the first voice log does not wait for the model."""
    from .stt.whisper_local import warm_up

    warm_up()
    log.info("Whisper ready")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    if stt.available():
        threading.Thread(target=_warm_up_whisper, daemon=True).start()
    yield


app = FastAPI(title="Spotter", lifespan=lifespan)


# ---------- status & reference data ----------

@app.get("/api/health")
def health():
    all_ex = exercises()
    return {
        "stt": {"model": WHISPER_MODEL, "ok": stt.available()},
        "llm": {"model": LLM_MODEL, "ok": llm.available()},
        "exercises": len(all_ex),
        "custom_exercises": sum(1 for e in all_ex if e.get("custom")),
    }


def _clean_list(items: list[str]) -> list[str]:
    """Trim each item, drop blanks and case-insensitive duplicates, keep the first spelling and the order."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        s = raw.strip()
        low = s.lower()
        if s and low not in seen:
            seen.add(low)
            out.append(s)
    return out


# Equipment a custom lift may have (names as in the exercise dataset); anything else is stored as "other".
_EQUIPMENT = {"barbell", "dumbbell", "cable", "machine", "kettlebell", "body only", "other"}


@app.get("/api/exercises")
def list_exercises():
    return exercises()


@app.post("/api/exercises")
def create_exercise(body: ExerciseIn, db: Session = Depends(get_session)):
    """Add a custom lift so it works in Voice, Manual, matching, and next-session planning."""
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Lift name is required.")
    if any(e["name"].lower() == name.lower() for e in exercises()):
        raise HTTPException(409, f"A lift named '{name}' already exists.")

    base_id = slug_id(name)
    ex_id = base_id
    n = 2
    existing_ids = by_id()
    while ex_id in existing_ids:
        ex_id = f"{base_id}_{n}"
        n += 1

    equipment = body.equipment.strip().lower() if body.equipment else "barbell"
    if equipment not in _EQUIPMENT:
        equipment = "other"
    bodyweight = True if equipment == "body only" else bool(body.bodyweight)
    aliases = [a for a in _clean_list(body.aliases) if a.lower() != name.lower()]
    muscles = _clean_list(body.primary_muscles)

    row = CustomExercise(
        id=ex_id,
        name=name,
        aliases_json=json.dumps(aliases),
        equipment=equipment,
        primary_muscles_json=json.dumps(muscles),
        bodyweight=bodyweight,
    )
    db.add(row)
    db.commit()
    invalidate_cache()
    return by_id()[ex_id]


@app.patch("/api/exercises/{exercise_id}")
def update_exercise(exercise_id: str, body: ExerciseIn, db: Session = Depends(get_session)):
    """Edit a custom lift's name, spoken aliases, equipment, muscles, or bodyweight flag."""
    existing = by_id().get(exercise_id)
    if existing and not existing.get("custom"):
        raise HTTPException(400, "Built-in lifts cannot be edited.")
    row = db.get(CustomExercise, exercise_id)
    if not row:
        raise HTTPException(404, "Lift not found.")

    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Lift name is required.")
    if any(e["id"] != exercise_id and e["name"].lower() == name.lower() for e in exercises()):
        raise HTTPException(409, f"A lift named '{name}' already exists.")

    equipment = body.equipment.strip().lower() if body.equipment else "barbell"
    if equipment not in _EQUIPMENT:
        equipment = "other"
    bodyweight = True if equipment == "body only" else bool(body.bodyweight)
    aliases = [a for a in _clean_list(body.aliases) if a.lower() != name.lower()]
    muscles = _clean_list(body.primary_muscles)

    row.name = name
    row.aliases_json = json.dumps(aliases)
    row.equipment = equipment
    row.primary_muscles_json = json.dumps(muscles)
    row.bodyweight = bodyweight
    db.add(row)
    db.commit()
    invalidate_cache()
    return by_id()[exercise_id]


@app.delete("/api/exercises/{exercise_id}")
def delete_exercise(exercise_id: str, db: Session = Depends(get_session)):
    """Delete a custom lift. Logged sets stay in history under their spoken name, but lose their exercise id,
    so they no longer get a next-session plan."""
    existing = by_id().get(exercise_id)
    if existing and not existing.get("custom"):
        raise HTTPException(400, "Built-in lifts cannot be deleted.")
    row = db.get(CustomExercise, exercise_id)
    if not row:
        raise HTTPException(404, "Lift not found.")

    orphans = db.exec(select(LoggedSet).where(LoggedSet.exercise_id == exercise_id)).all()
    for s in orphans:
        s.exercise_id = None
        db.add(s)
    db.delete(row)
    db.commit()
    invalidate_cache()
    return {"ok": True}


# ---------- users & sessions (one user per lifter) ----------

def _out(user: User, token: str | None = None) -> UserOut:
    return UserOut(id=user.id, name=user.name, unit=user.unit, created_at=user.created_at.isoformat(),
                   has_pin=user.pin_hash is not None, token=token)


def _issue_token(db: Session, user: User) -> str:
    t = AuthToken(token=auth.new_token(), user_id=user.id)
    db.add(t)
    db.commit()
    return t.token


@app.get("/api/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_session)):
    return [_out(u) for u in db.exec(select(User).order_by(User.name)).all()]


@app.post("/api/users", response_model=UserOut)
def create_user(body: UserIn, db: Session = Depends(get_session)):
    """Add a lifter, with an optional PIN. Adding a name that exists returns that lifter only if it has no PIN."""
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "name required")
    existing = db.exec(select(User).where(User.name == name)).first()
    if existing:
        if existing.pin_hash:
            raise HTTPException(409, f"'{name}' already exists and has a PIN. Pick it from the list to log in.")
        return _out(existing)
    user = User(name=name, unit=body.unit if body.unit in ("kg", "lb") else "kg",
                pin_hash=auth.hash_pin(body.pin) if body.pin else None)
    db.add(user)
    db.commit()
    db.refresh(user)
    return _out(user, _issue_token(db, user) if user.pin_hash else None)


def _check_pin(user: User, pin: str | None) -> None:
    """401 on a wrong PIN, 429 while locked out after too many wrong tries."""
    if wait := auth.locked_for(user.id):
        raise HTTPException(429, f"Too many wrong PINs. Try again in {wait} s.")
    ok = bool(pin) and auth.verify_pin(pin, user.pin_hash)
    auth.record_attempt(user.id, ok)
    if not ok:
        raise HTTPException(401, "Wrong PIN.")


@app.post("/api/users/{user_id}/login", response_model=UserOut)
def login(user_id: int, body: LoginIn, db: Session = Depends(get_session)):
    """Check a lifter's PIN and hand out a token for the phone to keep."""
    user = _user(db, user_id)
    if not user.pin_hash:
        return _out(user)
    _check_pin(user, body.pin)
    return _out(user, _issue_token(db, user))


@app.put("/api/users/{user_id}/pin", response_model=UserOut)
def change_pin(user_id: int, body: PinChangeIn, db: Session = Depends(get_session)):
    """Set, change or remove a PIN. Changing or removing one needs the current PIN and logs out other devices."""
    user = _user(db, user_id)
    if user.pin_hash:
        _check_pin(user, body.current_pin)
        for t in db.exec(select(AuthToken).where(AuthToken.user_id == user.id)).all():
            db.delete(t)
    user.pin_hash = auth.hash_pin(body.new_pin) if body.new_pin else None
    db.add(user)
    db.commit()
    db.refresh(user)
    return _out(user, _issue_token(db, user) if user.pin_hash else None)


def _user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "user not found")
    return user


# The Authorization header ("Bearer <token>") that endpoints for one lifter's log read.
AuthHeader = Annotated[str | None, Header()]


def _authorized(db: Session, user_id: int, authorization: str | None) -> User:
    """The lifter, if this request may see their log: always for a lifter without a PIN, otherwise only with
    a valid token from logging in ('Authorization: Bearer <token>')."""
    user = _user(db, user_id)
    if user.pin_hash:
        token = (authorization or "").removeprefix("Bearer ").strip()
        t = db.get(AuthToken, token) if token else None
        if not t or t.user_id != user.id or auth.token_expired(t.created_at):
            raise HTTPException(401, f"Log in as {user.name} with your PIN.")
    return user


@app.post("/api/sessions")
def start_session(body: SessionIn, db: Session = Depends(get_session), authorization: AuthHeader = None):
    _authorized(db, body.user_id, authorization)
    s = WorkoutSession(user_id=body.user_id, mode=body.mode if body.mode in ("voice", "manual") else "voice")
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


# ---------- logging: voice -> parsed card ----------

@app.post("/api/log/audio", response_model=LogResult)
def log_audio(file: UploadFile):
    """Phone uploads a recorded clip; returns the parsed set for the confirm card."""
    if not stt.available():
        raise HTTPException(503, "Speech-to-text (faster-whisper) is not installed on this server.")
    # Save the upload to a temp file Whisper can open by name, keeping its extension (Safari sends .m4a,
    # most other browsers .webm) so the decoder knows the format. delete=False keeps the file after the
    # `with` block closes it; the finally block below removes it.
    suffix = Path(file.filename or "a.webm").suffix or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(file.file.read())
    try:
        result = pipeline.from_audio(f.name)
    except ValueError as e:
        raise HTTPException(422, f"Couldn't understand that set: {e}")
    except Exception:
        log.exception("Voice log failed")
        raise HTTPException(422, "Couldn't read that recording. Try again, or log it in Manual.")
    finally:
        os.unlink(f.name)
    if not result.transcript:
        raise HTTPException(422, "No speech heard. Hold the button while you talk.")
    return result


# ---------- sets & plans ----------

def _set_reps(db: Session, ids: list[int]) -> dict[int, list[int]]:
    """Per-set reps for these logged sets, for the ones that have them."""
    if not ids:
        return {}
    rows = db.exec(select(SetDetail).where(SetDetail.logged_set_id.in_(ids))).all()
    return {d.logged_set_id: json.loads(d.reps_json) for d in rows}


def _with_set_reps(db: Session, rows: list[LoggedSet]) -> list[dict]:
    """Logged sets as JSON, each with `set_reps` (None when every set hit the same reps)."""
    detail = _set_reps(db, [r.id for r in rows])
    return [{**r.model_dump(), "set_reps": detail.get(r.id)} for r in rows]


def _history(db: Session, user_id: int, exercise_id: str, limit: int = 5) -> tuple[list[SetEntry], list[LoggedSet]]:
    """Last `limit` logged sets for one lift, newest first, as planner inputs plus the raw rows."""
    rows = db.exec(
        select(LoggedSet).where(LoggedSet.user_id == user_id, LoggedSet.exercise_id == exercise_id)
        .order_by(LoggedSet.created_at.desc(), LoggedSet.id.desc()).limit(limit)
    ).all()
    return [SetEntry(exercise=r.exercise_spoken, sets=r.sets, reps=r.reps, weight=r.weight, unit=r.unit,
                     rpe=r.rpe, notes=r.notes) for r in rows], rows


def _plan(db: Session, user_id: int, exercise_id: str) -> PlanSuggestion | None:
    """Rules pick the numbers, then the explainer adds the reason. None if the lift has no history."""
    history, rows = _history(db, user_id, exercise_id)
    if not history:
        return None
    suggestion = next_session(exercise_id, history, _set_reps(db, [rows[0].id]).get(rows[0].id))
    suggestion.exercise_name = name_of(exercise_id)
    # Cache the explanation by the plan's numbers, not by the newest row's id: SQLite reuses the id of a
    # deleted newest row, so an id key could return the old row's explanation for a different set.
    key = suggestion.model_dump_json(exclude={"explanation", "explained_by"})
    suggestion.explanation, suggestion.explained_by = explain(suggestion, cache_key=key)
    return suggestion


@app.post("/api/sets")
def save_set(body: SetIn, db: Session = Depends(get_session), authorization: AuthHeader = None):
    """Called after the user confirms (or edits) the card. Returns the saved set, the next-session plan, and any
    personal records it set."""
    _authorized(db, body.user_id, authorization)
    if body.exercise_id and body.exercise_id not in by_id():
        raise HTTPException(400, "unknown exercise_id")
    item = LoggedSet(**body.model_dump(exclude={"set_reps"}))
    earlier = db.exec(select(LoggedSet).where(LoggedSet.user_id == body.user_id, LoggedSet.exercise_id == item.exercise_id)
                      .order_by(LoggedSet.created_at)).all() if item.exercise_id else []
    db.add(item)
    db.commit()
    db.refresh(item)
    if body.set_reps:
        db.add(SetDetail(logged_set_id=item.id, reps_json=json.dumps(body.set_reps)))
        db.commit()
    plan = _plan(db, body.user_id, item.exercise_id) if item.exercise_id else None
    return {"set": _with_set_reps(db, [item])[0], "plan": plan, "records": records.new_records(earlier, item)}


@app.delete("/api/sets/{set_id}")
def delete_set(set_id: int, db: Session = Depends(get_session), authorization: AuthHeader = None):
    item = db.get(LoggedSet, set_id)
    if not item:
        raise HTTPException(404, "set not found")
    _authorized(db, item.user_id, authorization)
    if detail := db.get(SetDetail, set_id):
        db.delete(detail)
    db.delete(item)
    db.commit()
    return {"ok": True}


@app.get("/api/users/{user_id}/sets")
def list_sets(user_id: int, limit: int = 100, db: Session = Depends(get_session), authorization: AuthHeader = None):
    _authorized(db, user_id, authorization)
    rows = db.exec(
        select(LoggedSet).where(LoggedSet.user_id == user_id)
        .order_by(LoggedSet.created_at.desc(), LoggedSet.id.desc()).limit(limit)
    ).all()
    return _with_set_reps(db, rows)


@app.get("/api/users/{user_id}/plan")
def user_plan(user_id: int, db: Session = Depends(get_session), authorization: AuthHeader = None):
    """The individual plan: next session for every lift this user has logged, most recent first."""
    _authorized(db, user_id, authorization)
    ids = db.exec(
        select(LoggedSet.exercise_id, func.max(LoggedSet.created_at).label("last"))
        .where(LoggedSet.user_id == user_id, LoggedSet.exercise_id.is_not(None))
        .group_by(LoggedSet.exercise_id).order_by(func.max(LoggedSet.created_at).desc())
    ).all()
    return [p for ex_id, _ in ids if (p := _plan(db, user_id, ex_id))]


@app.get("/api/users/{user_id}/plan/{exercise_id}", response_model=PlanSuggestion)
def plan_one(user_id: int, exercise_id: str, db: Session = Depends(get_session), authorization: AuthHeader = None):
    _authorized(db, user_id, authorization)
    plan = _plan(db, user_id, exercise_id)
    if not plan:
        raise HTTPException(404, "no sets logged for this exercise yet")
    return plan


def _summarise(db: Session, body: WorkoutEndIn, authorization: str | None) -> tuple[WorkoutSummary, list[int]]:
    """Summarise every set logged in these sessions and plan the whole next workout.
    Each lift gets the same rules and LLM explanation as the per-set plan. The overview line is built from
    the rules only: in testing, the 2B model's whole-workout summaries got lifts and directions wrong."""
    user = _authorized(db, body.user_id, authorization)
    sessions = [s for sid in set(body.session_ids) if (s := db.get(WorkoutSession, sid)) and s.user_id == user.id]
    rows = db.exec(
        select(LoggedSet).where(LoggedSet.user_id == user.id, LoggedSet.session_id.in_([s.id for s in sessions]))
        .order_by(LoggedSet.created_at, LoggedSet.id)
    ).all() if sessions else []
    if not rows:
        raise HTTPException(404, "Nothing logged in this workout yet.")

    lifts = workout.group_lifts(rows, name_of, _set_reps(db, [r.id for r in rows]))
    plans = [p for lf in lifts if lf.exercise_id and (p := _plan(db, user.id, lf.exercise_id))]
    started = min([s.started_at for s in sessions] + [rows[0].created_at])
    ended = rows[-1].created_at
    summary = WorkoutSummary(
        started_at=started.isoformat(), ended_at=ended.isoformat(),
        minutes=max(1, round((ended - started).total_seconds() / 60)),
        unit=user.unit, lifts=lifts, totals=workout.totals(lifts), next_session=plans,
        overview=workout.overview_template(lifts, plans, user.unit),
    )
    return summary, sorted(s.id for s in sessions)


def _saved(row: WorkoutPlan) -> WorkoutSummary:
    summary = WorkoutSummary.model_validate_json(row.summary_json)
    summary.id, summary.saved_at = row.id, row.created_at.isoformat()
    return summary


@app.post("/api/workouts/end", response_model=WorkoutSummary)
def review_workout(body: WorkoutEndIn, db: Session = Depends(get_session), authorization: AuthHeader = None):
    """Finish workout: a review of the workout and its plan. Nothing is saved until the lifter ends it."""
    return _summarise(db, body, authorization)[0]


@app.post("/api/workouts", response_model=WorkoutSummary)
def save_workout(body: WorkoutEndIn, db: Session = Depends(get_session), authorization: AuthHeader = None):
    """End workout: save the workout and the next-session plan to the lifter's account.
    Ending the same sessions again (e.g. after logging one more set) replaces the saved plan."""
    summary, session_ids = _summarise(db, body, authorization)
    key = json.dumps(session_ids)
    row = db.exec(select(WorkoutPlan).where(WorkoutPlan.user_id == body.user_id,
                                            WorkoutPlan.session_ids_json == key)).first()
    if row:
        row.summary_json = summary.model_dump_json()
    else:
        row = WorkoutPlan(user_id=body.user_id, session_ids_json=key, summary_json=summary.model_dump_json())
    db.add(row)
    db.commit()
    db.refresh(row)
    return _saved(row)


@app.get("/api/users/{user_id}/workouts", response_model=list[WorkoutSummary])
def list_workouts(user_id: int, limit: int = 20, db: Session = Depends(get_session),
                  authorization: AuthHeader = None):
    """Saved workouts and their next-session plans, newest first."""
    _authorized(db, user_id, authorization)
    rows = db.exec(select(WorkoutPlan).where(WorkoutPlan.user_id == user_id)
                   .order_by(WorkoutPlan.created_at.desc(), WorkoutPlan.id.desc()).limit(limit)).all()
    return [_saved(r) for r in rows]


@app.get("/api/users/{user_id}/workouts/latest", response_model=WorkoutSummary)
def latest_workout(user_id: int, db: Session = Depends(get_session), authorization: AuthHeader = None):
    """The plan to follow next time: the most recently saved workout."""
    saved = list_workouts(user_id, limit=1, db=db, authorization=authorization)
    if not saved:
        raise HTTPException(404, "No saved workout yet.")
    return saved[0]


@app.get("/api/users/{user_id}/stats")
def user_stats(user_id: int, db: Session = Depends(get_session), authorization: AuthHeader = None):
    """Numbers for the 'You' page."""
    user = _authorized(db, user_id, authorization)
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
                {"date": x.created_at.isoformat(), "weight": x.weight, "unit": x.unit, "reps": x.reps, "sets": x.sets, "rpe": x.rpe})

    by_lift: dict[str, list[LoggedSet]] = {}
    for x in rows:
        if x.exercise_id:
            by_lift.setdefault(x.exercise_id, []).append(x)
    bests = {ex: b for ex, xs in by_lift.items() if (b := records.best(xs))}

    days = {x.created_at.date() for x in rows}
    return {
        "user": user,
        "entries": len(rows),
        "total_sets": sum(x.sets for x in rows),
        "training_days": len(days),
        "volume": round(sum((x.weight or 0) * x.sets * x.reps for x in rows)),
        "by_mode": by_mode,
        "progress": progress,
        "records": bests,
    }


# Serve the phone UI last so /api routes win.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
