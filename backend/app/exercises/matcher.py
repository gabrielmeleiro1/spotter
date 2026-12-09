"""Map a spoken exercise name to an exercise id from the open dataset (data/exercises/exercises.json)
plus any user-added custom lifts stored in SQLite."""
import json
import re
from functools import lru_cache

from rapidfuzz import fuzz, process
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from ..config import EXERCISES_PATH
from ..db import database
from ..db.models import CustomExercise


@lru_cache
def _core_exercises() -> list[dict]:
    """The built-in lifts from exercises.json (read once; the file never changes while the app runs)."""
    items = json.loads(EXERCISES_PATH.read_text(encoding="utf-8"))
    return [{**e, "custom": False} for e in items]


def _custom_exercises() -> list[dict]:
    """User-added lifts from SQLite, in the same shape as the built-in ones."""
    try:
        with Session(database.engine) as db:
            rows = db.exec(select(CustomExercise).order_by(CustomExercise.name)).all()
    except OperationalError:  # table not created yet (e.g. eval scripts that never start the app)
        return []
    out: list[dict] = []
    for r in rows:
        try:
            aliases = json.loads(r.aliases_json) if r.aliases_json else []
        except json.JSONDecodeError:
            aliases = []
        try:
            muscles = json.loads(r.primary_muscles_json) if r.primary_muscles_json else []
        except json.JSONDecodeError:
            muscles = []
        out.append({
            "id": r.id,
            "name": r.name,
            "dataset_name": r.name,
            "aliases": [a for a in aliases if isinstance(a, str) and a.strip()],
            "equipment": r.equipment or "other",
            "primary_muscles": [m for m in muscles if isinstance(m, str) and m.strip()],
            "secondary_muscles": [],
            "level": None,
            "bodyweight": bool(r.bodyweight),
            "custom": True,
        })
    return out


def slug_id(name: str) -> str:
    """Turn a display name like 'Bulgarian split squat' into a stable id 'Custom_Bulgarian_Split_Squat'."""
    parts = re.findall(r"[A-Za-z0-9]+", name.strip())
    slug = "_".join(p.capitalize() for p in parts) or "Lift"
    return f"Custom_{slug}"


def invalidate_cache() -> None:
    """Clear cached exercise lists after a custom lift is added, edited, or removed."""
    exercises.cache_clear()
    by_id.cache_clear()
    _names.cache_clear()


@lru_cache
def exercises() -> list[dict]:
    return [*_core_exercises(), *_custom_exercises()]


@lru_cache
def by_id() -> dict[str, dict]:
    return {e["id"]: e for e in exercises()}


@lru_cache
def _names() -> dict[str, str]:
    """Every spoken form (display name, dataset name, aliases) -> exercise id.
    Built-in lifts are registered first so a custom alias never shadows a core lift."""
    out: dict[str, str] = {}
    for e in exercises():
        for n in [e["name"], e.get("dataset_name", ""), *e.get("aliases", [])]:
            key = (n or "").strip().lower()
            if key:
                out.setdefault(key, e["id"])
    return out


def name_of(exercise_id: str | None) -> str | None:
    e = by_id().get(exercise_id or "")
    return e["name"] if e else None


def match(spoken: str, min_score: int = 75) -> tuple[str | None, float]:
    """Return (exercise_id, confidence 0-1). An exact name or alias scores 1.0; otherwise the closest fuzzy
    match is used if it scores at least min_score out of 100, else the id is None."""
    names = _names()
    key = (spoken or "").lower().strip()
    if not names or not key:
        return None, 0.0
    if key in names:
        return names[key], 1.0
    best, score, _ = process.extractOne(key, names.keys(), scorer=fuzz.WRatio)
    return (names[best], score / 100) if score >= min_score else (None, score / 100)


def find_in_text(text: str) -> str | None:
    """The longest exercise name or alias found as a whole word in a transcript, returned as that text
    (not an id). Longest wins so "front squat" beats "squat". Used by the regex parser."""
    t = f" {text.lower()} "
    hits = [n for n in _names() if f" {n} " in t or f" {n}," in t or f" {n}." in t]
    return max(hits, key=len) if hits else None
