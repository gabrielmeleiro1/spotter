"""Summarise a finished workout. Pure functions over logged rows, so they are easy to test.

The per-lift numbers for next time still come from planner.rules; this module only groups the
workout by lift, adds up totals, and sorts the next-session plans into the order the lifts were done.
"""
from ..db.models import LoggedSet
from ..schemas import PlanSuggestion, WorkoutLift


def group_lifts(rows: list[LoggedSet], name_of, set_reps: dict[int, list[int]] | None = None) -> list[WorkoutLift]:
    """One WorkoutLift per exercise, in the order each lift was first logged. rows must be oldest first.
    Unmatched entries (no exercise id) are grouped by their spoken name. set_reps maps a row id to the reps of
    each set when they differed (e.g. 5, 5, 3, 5), so totals count the reps actually done."""
    set_reps = set_reps or {}

    def reps_done(x: LoggedSet) -> int:
        return sum(set_reps[x.id]) if x.id in set_reps else x.sets * x.reps

    groups: dict[str, list[LoggedSet]] = {}
    for r in rows:
        groups.setdefault(r.exercise_id or f"spoken:{r.exercise_spoken.lower()}", []).append(r)
    lifts = []
    for xs in groups.values():
        first = xs[0]
        weights = [x.weight for x in xs if x.weight is not None]
        rpes = [x.rpe for x in xs if x.rpe is not None]
        lifts.append(WorkoutLift(
            exercise_id=first.exercise_id,
            exercise_name=(name_of(first.exercise_id) if first.exercise_id else None) or first.exercise_spoken,
            entries=[{"sets": x.sets, "reps": x.reps, "weight": x.weight, "unit": x.unit, "rpe": x.rpe,
                      "set_reps": set_reps.get(x.id)} for x in xs],
            total_sets=sum(x.sets for x in xs),
            total_reps=sum(reps_done(x) for x in xs),
            volume=round(sum((x.weight or 0) * reps_done(x) for x in xs), 1),
            top_weight=max(weights) if weights else None,
            max_rpe=max(rpes) if rpes else None,
        ))
    return lifts


def totals(lifts: list[WorkoutLift]) -> dict[str, float]:
    return {
        "lifts": len(lifts),
        "entries": sum(len(lf.entries) for lf in lifts),
        "sets": sum(lf.total_sets for lf in lifts),
        "reps": sum(lf.total_reps for lf in lifts),
        "volume": round(sum(lf.volume for lf in lifts)),
    }


# How each rule reads in the overview, so the template can say "add weight on Back squat and Deadlift".
RULE_PHRASES = {
    "add_weight": "add weight on",
    "add_rep": "one more rep on",
    "bodyweight_add_rep": "one more rep on",
    "hold_after_grind": "hold the weight on",
    "deload": "go lighter on",
    "repeat_missed": "repeat the missed reps on",
    "chosen_option": "your chosen plan on",
}


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def overview_template(lifts: list[WorkoutLift], plans: list[PlanSuggestion], unit: str) -> str:
    """One-paragraph overview of the workout and what changes next time, from the totals and the rules."""
    t = totals(lifts)
    head = (f"{t['lifts']:g} lift{'s' if t['lifts'] != 1 else ''} and {t['sets']:g} sets"
            + (f", {t['volume']:g} {unit} moved in total." if t["volume"] else "."))
    by_phrase: dict[str, list[str]] = {}
    for p in plans:
        by_phrase.setdefault(RULE_PHRASES.get(p.rule, p.rule), []).append(p.exercise_name or p.exercise_id)
    if not by_phrase:
        return head
    parts = [f"{phrase} {_join(names)}" for phrase, names in by_phrase.items()]
    return f"{head} Next time: {'; '.join(parts)}."
