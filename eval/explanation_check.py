"""Evaluate Qwen's plan explanations across synthetic workout histories covering all 5 progression rules.

Run from the repo root (with Ollama running):
  python -m eval.explanation_check

Writes eval/outputs/explanation_check.csv comparing Qwen's output with the deterministic template.
Checks word limit (<= 40), presence of the planned weight, and that no numbers were invented;
leaves a `reasoning_ok` column blank for quick manual review of whether Qwen stated the rule right.
"""
import csv
import re
import time
from collections import defaultdict

from backend.app.config import EVAL_OUTPUTS_DIR, LLM_MODEL
from backend.app.exercises.matcher import name_of
from backend.app.llm import client
from backend.app.llm.explainer import explain, template
from backend.app.planner.rules import INCREMENT, next_session
from backend.app.schemas import PlanSuggestion, SetEntry


def _s(ex: str, sets: int, reps: int, weight: float | None, unit: str = "kg",
       rpe: float | None = None, notes: str | None = None) -> SetEntry:
    return SetEntry(exercise=ex, sets=sets, reps=reps, weight=weight, unit=unit, rpe=rpe, notes=notes)


# 20 synthetic histories (4 per progression rule: add_weight, add_rep, hold_after_grind, deload, bodyweight_add_rep).
SCENARIOS: list[tuple[str, str, str, list[SetEntry]]] = [
    # add_weight
    ("e01", "add_weight", "Barbell_Squat", [_s("squat", 4, 8, 80, rpe=8.0, notes="felt solid")]),
    ("e02", "add_weight", "Barbell_Bench_Press_-_Medium_Grip", [_s("bench", 3, 8, 135, unit="lb", rpe=7.5)]),
    ("e03", "add_weight", "Standing_Military_Press", [_s("ohp", 3, 8, 42.5)]),
    ("e04", "add_weight", "Bent_Over_Barbell_Row", [_s("row", 4, 10, 60, rpe=6.5, notes="pretty easy")]),
    # add_rep
    ("e05", "add_rep", "Barbell_Squat", [_s("squat", 4, 5, 100, rpe=8.0)]),
    ("e06", "add_rep", "Barbell_Deadlift", [_s("deadlift", 3, 5, 225, unit="lb")]),
    ("e07", "add_rep", "Barbell_Incline_Bench_Press_-_Medium_Grip", [_s("incline", 3, 7, 62.5, rpe=8.5, notes="pretty tough")]),
    ("e08", "add_rep", "Romanian_Deadlift", [_s("rdl", 3, 6, 90, rpe=7.5)]),
    # hold_after_grind
    ("e09", "hold_after_grind", "Barbell_Squat", [_s("squat", 4, 5, 80, rpe=9.5, notes="last one was a grind")]),
    ("e10", "hold_after_grind", "Barbell_Deadlift", [_s("deadlift", 1, 5, 140, rpe=10.0, notes="all I had")]),
    ("e11", "hold_after_grind", "Barbell_Bench_Press_-_Medium_Grip", [_s("bench", 3, 8, 155, unit="lb", rpe=9.5, notes="barely got the last rep")]),
    ("e12", "hold_after_grind", "Pullups", [_s("pull ups", 3, 8, None, rpe=9.5, notes="to failure")]),
    # deload
    ("e13", "deload", "Barbell_Squat", [_s("squat", 4, 5, 80, rpe=10.0), _s("squat", 4, 5, 80, rpe=9.5)]),
    ("e14", "deload", "Barbell_Bench_Press_-_Medium_Grip", [_s("bench", 3, 6, 70, rpe=9.5), _s("bench", 3, 6, 70, rpe=9.5)]),
    ("e15", "deload", "Barbell_Deadlift", [_s("deadlift", 3, 3, 315, unit="lb", rpe=10.0), _s("deadlift", 3, 3, 315, unit="lb", rpe=9.5)]),
    ("e16", "deload", "Standing_Military_Press", [_s("ohp", 5, 5, 50, rpe=9.5), _s("ohp", 5, 5, 50, rpe=10.0)]),
    # bodyweight_add_rep
    ("e17", "bodyweight_add_rep", "Pullups", [_s("pull ups", 3, 8, None, rpe=8.0)]),
    ("e18", "bodyweight_add_rep", "Dips_-_Triceps_Version", [_s("dips", 4, 10, None)]),
    ("e19", "bodyweight_add_rep", "Pullups", [_s("pull ups", 4, 6, None, rpe=6.5, notes="felt smooth")]),
    ("e20", "bodyweight_add_rep", "Dips_-_Triceps_Version", [_s("dips", 3, 12, None, rpe=8.5, notes="tough last reps")]),
]


def _allowed_numbers(plan: PlanSuggestion) -> set[float]:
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


def check_explanation(plan: PlanSuggestion, text: str) -> dict:
    """Automated checks on an explanation: word count, next weight mentioned, no invented numbers."""
    words = len(text.split())
    found = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]
    allowed = _allowed_numbers(plan)
    invented = [f"{n:g}" for n in found if n not in allowed]
    ok_weight = "bodyweight" in text.lower() if plan.next_weight is None else plan.next_weight in found
    return {
        "words": words,
        "ok_words": words <= 40,
        "ok_next_weight": ok_weight,
        "ok_no_invented_nums": not invented,
        "invented_nums": ", ".join(invented),
    }


def _fmt_set(sets: int, reps: int, weight: float | None, unit: str, rpe: float | None = None) -> str:
    w = "bodyweight" if weight is None else f"{weight:g} {unit}"
    return f"{sets}x{reps} @ {w}" + (f" (RPE {rpe:g})" if rpe else "")


def main() -> None:
    if not client.available():
        raise SystemExit(f"LLM not reachable ({LLM_MODEL}): start Ollama first")

    rows = []
    for sid, expected_rule, ex_id, history in SCENARIOS:
        plan = next_session(ex_id, history)
        assert plan.rule == expected_rule, f"{sid}: expected {expected_rule}, got {plan.rule}"
        plan.exercise_name = name_of(ex_id)

        t0 = time.perf_counter()
        llm_text, source = explain(plan)
        secs = round(time.perf_counter() - t0, 3)
        assert source == "llm", f"{sid}: fell back to template"

        tmpl_text = template(plan)
        checks = check_explanation(plan, llm_text)
        last = plan.last or {}
        row = {
            "id": sid,
            "rule": plan.rule,
            "exercise": plan.exercise_name,
            "last": _fmt_set(last["sets"], last["reps"], last["weight"], plan.unit, last.get("rpe")),
            "next": _fmt_set(plan.next_sets, plan.next_reps, plan.next_weight, plan.unit),
            "seconds": secs,
            **checks,
            "llm_explanation": llm_text,
            "template_explanation": tmpl_text,
            "reasoning_ok": "",  # fill in manually (yes/no) when reviewing rule accuracy
        }
        rows.append(row)
        flag = "" if (checks["ok_words"] and checks["ok_next_weight"] and checks["ok_no_invented_nums"]) else " [CHECK]"
        print(f"\n[{sid}] {plan.rule} | {plan.exercise_name}: {row['last']} -> {row['next']}{flag}")
        print(f"  Qwen ({checks['words']}w, {secs:.2f}s): {llm_text}")
        print(f"  Template:         {tmpl_text}")
        if checks["invented_nums"]:
            print(f"  Unexpected nums:  {checks['invented_nums']}")

    EVAL_OUTPUTS_DIR.mkdir(exist_ok=True)
    out = EVAL_OUTPUTS_DIR / "explanation_check.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    print(f"\nSummary ({LLM_MODEL}, {n} synthetic scenarios, median {sorted(r['seconds'] for r in rows)[n // 2]:.2f}s):")
    print(f"  <= 40 words:         {sum(r['ok_words'] for r in rows)}/{n}")
    print(f"  mentions next load:  {sum(r['ok_next_weight'] for r in rows)}/{n}")
    print(f"  no invented numbers: {sum(r['ok_no_invented_nums'] for r in rows)}/{n}")
    by_rule = defaultdict(list)
    for r in rows:
        by_rule[r["rule"]].append(r["ok_words"] and r["ok_next_weight"] and r["ok_no_invented_nums"])
    print("  all auto checks by rule: " + ", ".join(f"{k} {sum(v)}/{len(v)}" for k, v in sorted(by_rule.items())))
    print(f"\nSaved to {out.relative_to(EVAL_OUTPUTS_DIR.parent.parent)} (review `reasoning_ok` column manually)")


if __name__ == "__main__":
    main()
