"""Count what lifters did with the plan options: the measure of the user evaluation.

Explicit: of the offers a lifter answered, how many did they accept (and was the option they picked written by
Qwen or by the rules), and how many did they decline. Offers never answered are counted apart as "no answer".
Implicit: for an accepted offer, did the next set logged for that lift match the chosen option (same sets, reps
and weight)? That is "followed", i.e. the lifter actually used the plan, not just tapped it.

Used by GET /api/users/{id}/stats and by eval/plan_acceptance.py, so the API and the report count the same way.
"""
import json
from collections.abc import Iterable


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


def summarise(offers: Iterable, sets: Iterable) -> dict:
    """offers: PlanOfferRow-like objects; sets: LoggedSet-like objects of the same lifters (any order)."""
    offers, sets = list(offers), sorted(sets, key=lambda s: (s.created_at, s.id or 0))
    answered = [o for o in offers if o.decision in ("accepted", "declined")]
    accepted = [o for o in answered if o.decision == "accepted"]
    by_source = {src: sum(1 for o in accepted if o.chosen_source == src) for src in ("qwen", "rules")}
    qwen_offered = [o for o in answered if o.generated_by == "qwen"]

    checked = followed = 0
    for o in accepted:
        opt = next((x for x in json.loads(o.options_json) if x["key"] == o.chosen_key), None)
        after = o.decided_at or o.created_at
        nxt = next((s for s in sets if s.user_id == o.user_id and s.exercise_id == o.exercise_id
                    and s.created_at > after), None)
        if opt is None or nxt is None:
            continue  # nothing logged for this lift since the choice yet
        checked += 1
        same_w = (nxt.weight is None and opt["weight"] is None) or (
            nxt.weight is not None and opt["weight"] is not None and abs(nxt.weight - opt["weight"]) < 0.01)
        followed += int(nxt.sets == opt["sets"] and nxt.reps == opt["reps"] and same_w)

    return {
        "offers": len(offers),
        "answered": len(answered),
        "no_answer": len(offers) - len(answered),
        "accepted": len(accepted),
        "declined": len(answered) - len(accepted),
        "acceptance_rate": _rate(len(accepted), len(answered)),
        "accepted_qwen": by_source["qwen"],
        "accepted_rules": by_source["rules"],
        # Among answered offers that included at least one Qwen option: how often a Qwen option was picked.
        "qwen_offered": len(qwen_offered),
        "qwen_pick_rate": _rate(sum(1 for o in qwen_offered if o.chosen_source == "qwen"), len(qwen_offered)),
        "follow_checked": checked,
        "followed": followed,
        "follow_rate": _rate(followed, checked),
    }
