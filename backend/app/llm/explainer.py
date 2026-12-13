"""Write the human reason for a plan change. The numbers come from the rules, never the LLM."""
import logging

import httpx

from ..planner.rules import RULES
from ..schemas import PlanSuggestion
from .checks import check_explanation, is_safe_to_show
from .client import available, chat
from .prompts import EXPLAIN_SYSTEM

log = logging.getLogger(__name__)

# Keyed by the plan (last session, rule and next numbers): the explanation only changes when the plan does,
# so reloading the You page or the side panel does not re-ask the LLM. Only LLM texts are cached.
_cache: dict[str, tuple[str, str]] = {}


def _fmt(w: float | None, unit: str) -> str:
    """80.0, "kg" -> "80 kg"; no weight -> "bodyweight"."""
    if w is None:
        return "bodyweight"
    return f"{w:g} {unit}"


def template(plan: PlanSuggestion) -> str:
    """Fixed-wording explanation, used when the LLM is off or its call fails.
    eval/explanation_check.py also saves it next to the LLM text for comparison."""
    last = plan.last or {}
    lw = _fmt(last.get("weight"), plan.unit)
    nw = _fmt(plan.next_weight, plan.unit)
    did = f"{last.get('sets')}x{last.get('reps')} at {lw}"
    return {
        "hold_after_grind": f"Last time {did} was close to failure, so keep {nw} and own those reps before adding weight.",
        "add_weight": f"You hit {did} with reps to spare, so add a little weight ({nw}) and start back at {plan.next_reps} reps.",
        "add_rep": f"You did {did}. Stay at {nw} and aim for one more rep ({plan.next_reps}) per set.",
        "bodyweight_add_rep": f"You did {did}. Add a rep per set ({plan.next_reps}) before adding any load.",
        "deload": f"The last two sessions were both grinds, so drop to {nw} for a lighter week and build back up.",
        "repeat_missed": (f"Last time your sets at {lw} went {', '.join(map(str, last.get('set_reps') or []))} reps, "
                          f"short of {last.get('reps')}. Stay at {nw} and get all {plan.next_reps} reps on every set first."),
    }.get(plan.rule, RULES.get(plan.rule, ""))  # unknown rule: fall back to its one-line description


def explain(plan: PlanSuggestion, cache_key: str | None = None, check: bool = True) -> tuple[str, str]:
    """Returns (text, source) where source is 'llm' or 'template'.
    With check (the app's default), an LLM answer that fails the automatic checks in llm/checks.py (too long,
    an invented number, or a wrong number written as a weight) is replaced by the template. The evaluation
    passes check=False to score the raw model output.
    With a cache_key, the result is reused for the same plan. When the LLM is down or errors, the template is
    not cached, so the LLM is tried again once it is back."""
    if cache_key and cache_key in _cache:
        return _cache[cache_key]
    result = (template(plan), "template")
    answered = False
    if available():
        last = plan.last or {}
        user = (
            f"Exercise: {plan.exercise_name or plan.exercise_id}. "
            f"Last session: {last.get('sets')} sets of {last.get('reps')} at {_fmt(last.get('weight'), plan.unit)}"
            f"{' (reps per set: ' + ', '.join(map(str, last['set_reps'])) + ')' if last.get('set_reps') else ''}"
            f"{', RPE ' + format(last['rpe'], 'g') if last.get('rpe') else ''}"
            f"{', note: ' + last['notes'] if last.get('notes') else ''}. "
            f"Rule applied: {plan.rule} ({RULES.get(plan.rule, '')}). "
            f"Next session: {plan.next_sets} sets of {plan.next_reps} at {_fmt(plan.next_weight, plan.unit)}."
        )
        try:
            text = chat(EXPLAIN_SYSTEM, user).strip().strip('"')
            answered = True
            checks = check_explanation(plan, text) if text and check else None
            if text and (checks is None or is_safe_to_show(checks)):
                result = (text, "llm")
            elif text:
                log.info("LLM explanation rejected (%s words, invented %r, wrong weights %r), using template: %s",
                         checks["words"], checks["invented_nums"], checks["wrong_weights"], text)
        except httpx.HTTPError as e:
            log.warning("LLM explanation failed, using template: %s", e)
    # A rejected answer is cached as the template too: at temperature 0 the model would give the same answer.
    if cache_key and answered:
        _cache[cache_key] = result
    return result
