"""Write the human reason for a plan change. The numbers come from the rules, never the LLM."""
from ..schemas import PlanSuggestion
from .client import chat
from .prompts import EXPLAIN_SYSTEM


def explain(last: dict, plan: PlanSuggestion) -> str:
    user = (
        f"Last session: {last}. Rule applied: {plan.rule}. "
        f"Next session: {plan.next_sets}x{plan.next_reps} at {plan.next_weight}."
    )
    return chat(EXPLAIN_SYSTEM, user).strip()
