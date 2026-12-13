"""Automatic checks on an LLM plan explanation. The app uses them to drop a bad explanation for the
template; eval/explanation_check.py uses the same checks to score the model offline."""
import re

from ..planner.rules import INCREMENT
from ..schemas import PlanSuggestion

MAX_WORDS = 40  # the explain prompt asks for at most 40 words; the evaluation holds the model to this
APP_MAX_WORDS = 55  # what the app still shows: a few words over is fine, a rambling answer is not
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WEIGHT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:kg|kilo|lb|pound)", re.IGNORECASE)
# Code names leaking into the text, e.g. 'your last session had a "repeat_missed" rule' or 'next_weight'.
_CODE_NAME = re.compile(r"\b[A-Za-z]+_[A-Za-z_]+\b")


def allowed_numbers(plan: PlanSuggestion) -> set[float]:
    """Numbers an explanation may mention: the last and next session, plus the rule's own step
    (the plate jump, one rep, or 'two sessions' and '10%' for a deload)."""
    last = plan.last or {}
    nums = {
        plan.next_sets, plan.next_reps, plan.next_weight,
        last.get("sets"), last.get("reps"), last.get("weight"), last.get("rpe"),
        *(last.get("set_reps") or []),
    }
    if plan.rule == "add_weight":
        nums.add(INCREMENT[plan.unit])
    elif plan.rule in ("add_rep", "bodyweight_add_rep"):
        nums.add(1.0)
    elif plan.rule == "deload":
        nums.update({2.0, 10.0})
    return {float(n) for n in nums if n is not None}


def allowed_weights(plan: PlanSuggestion) -> set[float]:
    """Numbers that may be written with a unit ('82.5 kg'): the last and next weight and the change
    between them. Catches a real number used as the wrong thing, e.g. the rep count '6' written as '6kg'."""
    last_w = (plan.last or {}).get("weight")
    ws = {last_w, plan.next_weight}
    if last_w is not None and plan.next_weight is not None and last_w != plan.next_weight:
        ws.add(round(abs(plan.next_weight - last_w), 2))
    return {float(w) for w in ws if w is not None}


def check_explanation(plan: PlanSuggestion, text: str) -> dict:
    """Word count, next weight mentioned, no invented numbers, and no wrong number written as a weight."""
    words = len(text.split())
    found = [float(x) for x in _NUMBER.findall(text)]
    allowed = allowed_numbers(plan)
    invented = [f"{n:g}" for n in found if n not in allowed]
    wrong_weights = [f"{float(x):g}" for x in _WEIGHT.findall(text) if float(x) not in allowed_weights(plan)]
    ok_weight = "bodyweight" in text.lower() if plan.next_weight is None else plan.next_weight in found
    code_names = sorted(set(_CODE_NAME.findall(text)))
    return {
        "words": words,
        "ok_words": words <= MAX_WORDS,
        "ok_next_weight": ok_weight,
        "ok_no_invented_nums": not invented,
        "invented_nums": ", ".join(invented),
        "ok_weights": not wrong_weights,
        "wrong_weights": ", ".join(wrong_weights),
        "ok_plain_words": not code_names,
        "code_names": ", ".join(code_names),
    }


def is_safe_to_show(checks: dict) -> bool:
    """What the app requires before showing an LLM explanation: no invented numbers, no wrong weights, no code
    names such as rule ids, and at most APP_MAX_WORDS. Mentioning the next weight is not required: the plan card already shows the numbers.
    On the saved evaluation run this keeps 19 of 20 answers and drops the one that invents '1.5kg'."""
    return (checks["words"] <= APP_MAX_WORDS and checks["ok_no_invented_nums"] and checks["ok_weights"]
            and checks.get("ok_plain_words", True))
