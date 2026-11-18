"""Map a spoken exercise name to an exercise id from the open dataset (data/exercises/exercises.json)."""
import json
from functools import lru_cache

from rapidfuzz import fuzz, process

from ..config import ROOT

DATA = ROOT / "data" / "exercises" / "exercises.json"


@lru_cache
def exercises() -> list[dict]:
    if not DATA.exists():
        return []
    return json.loads(DATA.read_text(encoding="utf-8"))


@lru_cache
def by_id() -> dict[str, dict]:
    return {e["id"]: e for e in exercises()}


@lru_cache
def _names() -> dict[str, str]:
    """Every spoken form (display name, dataset name, aliases) -> exercise id."""
    out: dict[str, str] = {}
    for e in exercises():
        for n in [e["name"], e.get("dataset_name", ""), *e.get("aliases", [])]:
            if n:
                out[n.lower()] = e["id"]
    return out


def name_of(exercise_id: str | None) -> str | None:
    e = by_id().get(exercise_id or "")
    return e["name"] if e else None


def match(spoken: str, min_score: int = 75) -> tuple[str | None, float]:
    """Return (exercise_id, confidence 0-1). Exact alias first, then fuzzy."""
    names = _names()
    key = (spoken or "").lower().strip()
    if not names or not key:
        return None, 0.0
    if key in names:
        return names[key], 1.0
    best, score, _ = process.extractOne(key, names.keys(), scorer=fuzz.WRatio)
    return (names[best], score / 100) if score >= min_score else (None, score / 100)


def find_in_text(text: str) -> str | None:
    """Longest alias that appears in a free-text transcript (used by the rules parser)."""
    t = f" {text.lower()} "
    hits = [n for n in _names() if f" {n} " in t or f" {n}," in t or f" {n}." in t]
    return max(hits, key=len) if hits else None
