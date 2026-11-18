"""Deterministic, conservative progression rules. These decide the numbers; the LLM only explains them.

Double progression: work up from BOTTOM_OF_RANGE to TOP_OF_RANGE reps at one weight, then add
the smallest plate jump and start again at the bottom. Hard sets hold the weight, and two hard
sessions in a row trigger a small deload. Spotter is not medical advice, so the jumps are capped.
"""
from ..schemas import PlanSuggestion, SetEntry

INCREMENT = {"kg": 2.5, "lb": 5.0}
DELOAD = 0.9  # 10% lighter after two grinds in a row
TOP_OF_RANGE = 8
BOTTOM_OF_RANGE = 5
GRIND_RPE = 9.5
EASY_ENOUGH_RPE = 8.5

RULES = {
    "hold_after_grind": "last session was near failure: keep the weight and reps",
    "deload": "two near-failure sessions in a row: drop the weight about 10%",
    "add_weight": "top of the rep range with reps in reserve: add the smallest jump, reset reps",
    "add_rep": "inside the rep range: same weight, one more rep",
    "bodyweight_add_rep": "bodyweight lift: add a rep",
}


def _round_to_plate(w: float, unit: str) -> float:
    step = INCREMENT.get(unit, 2.5)
    return round(round(w / step) * step, 2)


def next_session(exercise_id: str, history: list[SetEntry]) -> PlanSuggestion:
    """history[0] is the most recent session for this exercise."""
    last = history[0]
    w, rpe, unit = last.weight, last.rpe, last.unit or "kg"

    def plan(sets, reps, weight, rule):
        return PlanSuggestion(exercise_id=exercise_id, next_sets=sets, next_reps=reps, next_weight=weight,
                              unit=unit, rule=rule, last=last.model_dump())

    hard = rpe is not None and rpe >= GRIND_RPE
    prev_hard = len(history) > 1 and history[1].rpe is not None and history[1].rpe >= GRIND_RPE

    # Two grinds in a row at the same weight: back off a little.
    if hard and prev_hard and w is not None and history[1].weight == w:
        return plan(last.sets, last.reps, _round_to_plate(w * DELOAD, unit), "deload")

    # Hard / grind: keep the weight.
    if hard:
        return plan(last.sets, last.reps, w, "hold_after_grind")

    # Bodyweight: just add reps.
    if w is None:
        return plan(last.sets, last.reps + 1, None, "bodyweight_add_rep")

    # Hit top of rep range comfortably: add weight, drop reps.
    if last.reps >= TOP_OF_RANGE and (rpe is None or rpe <= EASY_ENOUGH_RPE):
        return plan(last.sets, BOTTOM_OF_RANGE, w + INCREMENT.get(unit, 2.5), "add_weight")

    # Otherwise: same weight, one more rep.
    return plan(last.sets, min(last.reps + 1, TOP_OF_RANGE), w, "add_rep")
