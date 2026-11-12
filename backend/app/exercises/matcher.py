"""Map a spoken exercise name to an exercise id from the open dataset."""
import json
from functools import lru_cache
from pathlib import Path

from rapidfuzz import fuzz, process

DATA = Path("data/exercises/exercises.json")

# Common gym slang -> canonical name.
ALIASES = {
    "bench": "barbell bench press",
    "flat bench": "barbell bench press",
    "squats": "barbell squat",
    "ohp": "overhead press",
    "rdl": "romanian deadlift",
}


@lru_cache
def _exercises() -> dict[str, str]:
    """name -> id. TODO: adapt to the chosen dataset's format."""
    if not DATA.exists():
        return {}
    items = json.loads(DATA.read_text())
    return {e["name"].lower(): e["id"] for e in items}


def match(spoken: str, min_score: int = 75) -> tuple[str | None, float]:
    name = ALIASES.get(spoken.lower().strip(), spoken.lower())
    choices = _exercises()
    if not choices:
        return None, 0.0
    best, score, _ = process.extractOne(name, choices.keys(), scorer=fuzz.WRatio)
    return (choices[best], score / 100) if score >= min_score else (None, score / 100)
