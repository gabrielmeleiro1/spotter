"""Personal records: an estimated one-rep max (e1RM) per entry, the best per lift, and new records on save.

e1RM uses the Epley formula, weight x (1 + reps / 30), which is a fair guide up to about 12 reps. Higher-rep sets
and bodyweight sets get no e1RM. Pure functions over logged rows, so they are easy to test.
"""
from ..db.models import LoggedSet

MAX_E1RM_REPS = 12


def e1rm(weight: float | None, reps: int) -> float | None:
    """Estimated one-rep max, rounded to 0.5. None for bodyweight or more than MAX_E1RM_REPS reps."""
    if weight is None or weight <= 0 or reps < 1 or reps > MAX_E1RM_REPS:
        return None
    return weight if reps == 1 else round(weight * (1 + reps / 30) * 2) / 2


def best(rows: list[LoggedSet]) -> dict | None:
    """Best e1RM and heaviest weight among one lift's rows (oldest first wins a tie). None if no weighted row."""
    weighted = [r for r in rows if r.weight is not None]
    if not weighted:
        return None
    top = max(weighted, key=lambda r: r.weight)
    scored = [(e, r) for r in weighted if (e := e1rm(r.weight, r.reps)) is not None]
    out = {
        "unit": top.unit,
        "heaviest": {"weight": top.weight, "reps": top.reps, "date": top.created_at.isoformat()},
        "e1rm": None,
    }
    if scored:
        e, r = max(scored, key=lambda x: x[0])
        out["e1rm"] = {"value": e, "weight": r.weight, "reps": r.reps, "date": r.created_at.isoformat()}
    return out


def new_records(previous: list[LoggedSet], item: LoggedSet) -> list[dict]:
    """Records this entry beats, compared with the lift's earlier entries. The first time a lift is logged
    sets no record (there is nothing to beat yet)."""
    old = best(previous)
    if old is None or item.weight is None:
        return []
    found = []
    e = e1rm(item.weight, item.reps)
    if e is not None and old["e1rm"] and e > old["e1rm"]["value"]:
        found.append({"kind": "e1rm", "value": e, "previous": old["e1rm"]["value"], "unit": item.unit})
    if item.weight > old["heaviest"]["weight"]:
        found.append({"kind": "weight", "value": item.weight, "previous": old["heaviest"]["weight"], "unit": item.unit})
    return found
