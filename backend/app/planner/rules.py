"""Deterministic, conservative progression rules. These decide the numbers; the LLM only explains them.

Double progression: work up from BOTTOM_OF_RANGE to TOP_OF_RANGE reps at one weight, then add
the smallest plate jump and start again at the bottom. A near-failure session (RPE >= GRIND_RPE) or a set
that fell short of its target reps holds the weight and reps, and two grinds in a row at the same weight
trigger a ~10% deload. Spotter is not medical advice, so increases
stay small: at most one plate jump or one rep per session, and weighted lifts never go past TOP_OF_RANGE reps
(bodyweight lifts have no weight to add, so their reps keep climbing).
"""
from ..schemas import PlanSuggestion, SetEntry

INCREMENT = {"kg": 2.5, "lb": 5.0}
DELOAD = 0.9  # 10% lighter after two grinds in a row
TOP_OF_RANGE = 8
BOTTOM_OF_RANGE = 5
GRIND_RPE = 9.5        # at or above: near failure ("a grind"), hold the weight. Plain "hard" is 8.5, below this.
EASY_ENOUGH_RPE = 8.5  # at or below (or no RPE given): reps to spare, weight may go up; RPE 9 adds a rep inside the range, or holds at/above TOP_OF_RANGE

RULES = {
    "hold_after_grind": "last session was near failure: keep the weight and reps",
    "deload": "two near-failure sessions in a row: drop the weight about 10%",
    "add_weight": "top of the rep range with reps in reserve: add the smallest jump, reset reps",
    "add_rep": "inside the rep range: same weight, one more rep",
    "bodyweight_add_rep": "bodyweight lift: add a rep",
    "repeat_missed": "a set fell short of its target reps: same weight and reps until every set is complete",
}
# Rules that need the reps of each set, which only a logged session has (the eval scenarios do not).
PER_SET_RULES = {"repeat_missed"}


def _round_to_plate(w: float, unit: str) -> float:
    step = INCREMENT.get(unit, 2.5)
    return round(round(w / step) * step, 2)


def next_session(exercise_id: str, history: list[SetEntry], last_set_reps: list[int] | None = None) -> PlanSuggestion:
    """history[0] is the most recent session for this exercise. last_set_reps are the reps of each of its
    sets when they differed (e.g. [5, 5, 5, 4]); history[0].reps is then the target per set."""
    last = history[0]
    w, rpe, unit = last.weight, last.rpe, last.unit or "kg"

    def plan(sets, reps, weight, rule):
        return PlanSuggestion(exercise_id=exercise_id, next_sets=sets, next_reps=reps, next_weight=weight,
                              unit=unit, rule=rule, last={**last.model_dump(), "set_reps": last_set_reps})

    hard = rpe is not None and rpe >= GRIND_RPE
    prev_hard = len(history) > 1 and history[1].rpe is not None and history[1].rpe >= GRIND_RPE

    # Two grinds in a row at the same weight: back off a little.
    if hard and prev_hard and w is not None and history[1].weight == w:
        return plan(last.sets, last.reps, _round_to_plate(w * DELOAD, unit), "deload")

    # A set fell short of the target: repeat the same session until every set is complete.
    if last_set_reps and min(last_set_reps) < last.reps:
        return plan(last.sets, last.reps, w, "repeat_missed")

    # Near failure (RPE >= GRIND_RPE): keep the weight and reps.
    if hard:
        return plan(last.sets, last.reps, w, "hold_after_grind")

    # Bodyweight: just add reps.
    if w is None:
        return plan(last.sets, last.reps + 1, None, "bodyweight_add_rep")

    # Top of (or above) the rep range: add weight if there were reps to spare, otherwise hold weight and reps.
    if last.reps >= TOP_OF_RANGE:
        if rpe is None or rpe <= EASY_ENOUGH_RPE:
            return plan(last.sets, BOTTOM_OF_RANGE, w + INCREMENT.get(unit, 2.5), "add_weight")
        return plan(last.sets, last.reps, w, "hold_after_grind")

    # Otherwise: same weight, one more rep.
    return plan(last.sets, min(last.reps + 1, TOP_OF_RANGE), w, "add_rep")
