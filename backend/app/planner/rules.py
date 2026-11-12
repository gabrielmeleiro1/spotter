"""Deterministic, conservative progression rules. These decide the numbers;.

"""
from ..schemas import PlanSuggestion, SetEntry

MAX_INCREASE_KG = 2.5
TOP_OF_RANGE = 8  # double progression: work up to this many reps, then add weight
BOTTOM_OF_RANGE = 5


def next_session(exercise_id: str, last: SetEntry) -> PlanSuggestion:
    w = last.weight
    rpe = last.rpe

    # Hard / grind: keep the weight.
    if rpe is not None and rpe >= 9.5:
        return PlanSuggestion(exercise_id=exercise_id, next_sets=last.sets, next_reps=last.reps,
                              next_weight=w, rule="hold_after_grind")

    # Hit top of rep range comfortably: add weight, drop reps.
    if last.reps >= TOP_OF_RANGE and (rpe is None or rpe <= 8.5) and w is not None:
        return PlanSuggestion(exercise_id=exercise_id, next_sets=last.sets, next_reps=BOTTOM_OF_RANGE,
                              next_weight=w + MAX_INCREASE_KG, rule="add_weight")

    # Otherwise: same weight, one more rep.
    return PlanSuggestion(exercise_id=exercise_id, next_sets=last.sets,
                          next_reps=min(last.reps + 1, TOP_OF_RANGE), next_weight=w, rule="add_rep")
