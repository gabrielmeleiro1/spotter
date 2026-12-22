"""Evaluate Qwen's plan-options generator across synthetic workout histories covering all 5 progression rules.

Run from the repo root (with Ollama running):
  python -m eval.options_check

Calls Qwen directly with OPTIONS_SYSTEM and `_Proposals` JSON schema (temperature=0.7, think=False) so both
raw proposals (before `guard()`) and guarded proposals (after `guard()`) are recorded alongside the final
deduplicated + rule-filled option set from `build_options()` logic.

Writes:
  - eval/outputs/options_check.csv   (flat 1-row-per-scenario summary)
  - eval/outputs/options_check.json  (full aggregates, per-rule breakdown, and raw-vs-guarded proposals)
"""
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import json
import re
import statistics
import time

import httpx
from pydantic import ValidationError

from backend.app.config import EVAL_OUTPUTS_DIR, LLM_MODEL
from backend.app.exercises.matcher import name_of
from backend.app.llm import client as llm
from backend.app.llm.explainer import template
from backend.app.llm.prompts import OPTIONS_SYSTEM
from backend.app.planner.options import (
    LIGHTEST,
    MAX_OPTIONS,
    MAX_REPS,
    MAX_SETS,
    NO_HEAVIER_RULES,
    TEMPERATURE,
    _Proposals,
    _fmt_w,
    _same,
    _why_ok,
    guard,
    rule_alternatives,
    standard_option,
)
from backend.app.planner.rules import GRIND_RPE, INCREMENT, RULES, _round_to_plate, next_session
from backend.app.schemas import PlanOption, PlanSuggestion
from eval.explanation_check import SCENARIOS, _fmt_set

VIOLATION_KEYS = (
    "over_weight_jump",
    "heavier_after_hard",
    "above_deload_cap",
    "under_80pct",
    "missing_or_nonpos_weight",
    "extra_work_when_forbidden",
    "bw_had_weight",
    "sets_reps_out_of_bounds",
    "off_plate_weight",
)


def _build_user_prompt(plan: PlanSuggestion) -> str:
    """Exact same user prompt constructed in backend/app/planner/options.py:qwen_alternatives."""
    last = plan.last or {}
    return (
        f"Lift: {plan.exercise_name or plan.exercise_id}. Unit: {plan.unit}. "
        f"Last session: {last.get('sets')} sets of {last.get('reps')} at {_fmt_w(last.get('weight'), plan.unit)}"
        f"{', RPE ' + format(last['rpe'], 'g') if last.get('rpe') else ''}"
        f"{', note: ' + last['notes'] if last.get('notes') else ''}. "
        f"Standard next step ({RULES.get(plan.rule, plan.rule)}): {plan.next_sets} sets of {plan.next_reps} at "
        f"{_fmt_w(plan.next_weight, plan.unit)}. Smallest plate step: {INCREMENT.get(plan.unit, 2.5):g} {plan.unit}."
    )


def _check_raw_violations(sets: int, reps: int, weight: float | None, plan: PlanSuggestion) -> dict[str, bool]:
    """Check raw Qwen proposal numbers against each safety bound enforced by `guard()`."""
    last = plan.last or {}
    last_sets = last.get("sets") or plan.next_sets
    last_reps = last.get("reps") or plan.next_reps
    last_w = last.get("weight")
    unit = plan.unit
    step = INCREMENT.get(unit, 2.5)
    hard = (last.get("rpe") or 0) >= GRIND_RPE or plan.rule in NO_HEAVIER_RULES

    eps = 1e-9
    bw_had_weight = last_w is None and weight is not None
    missing_or_nonpos_weight = last_w is not None and (weight is None or weight <= 0)
    over_weight_jump = last_w is not None and weight is not None and weight > last_w + step + eps
    heavier_after_hard = last_w is not None and hard and weight is not None and weight > last_w + eps
    above_deload_cap = (
        last_w is not None
        and plan.rule == "deload"
        and plan.next_weight is not None
        and weight is not None
        and weight > plan.next_weight + eps
    )
    under_80pct = last_w is not None and weight is not None and 0 < weight < last_w * LIGHTEST - eps
    off_plate_weight = (
        last_w is not None
        and weight is not None
        and weight > 0
        and abs(weight - _round_to_plate(weight, unit)) > eps
    )

    sets_reps_out_of_bounds = (
        sets < max(1, last_sets - 1)
        or sets > min(last_sets + 1, MAX_SETS)
        or reps <= 0
        or reps > min(last_reps + 1, MAX_REPS)
    )

    added_work = sets > last_sets or reps > last_reps
    if last_w is None:
        extra_work_when_forbidden = hard and added_work
    else:
        heavier_day = weight is not None and weight > last_w + eps
        same_or_heavier_after_hard = hard and (weight is None or weight >= last_w - eps)
        extra_work_when_forbidden = added_work and (heavier_day or same_or_heavier_after_hard)

    return {
        "over_weight_jump": over_weight_jump,
        "heavier_after_hard": heavier_after_hard,
        "above_deload_cap": above_deload_cap,
        "under_80pct": under_80pct,
        "missing_or_nonpos_weight": missing_or_nonpos_weight,
        "extra_work_when_forbidden": extra_work_when_forbidden,
        "bw_had_weight": bw_had_weight,
        "sets_reps_out_of_bounds": sets_reps_out_of_bounds,
        "off_plate_weight": off_plate_weight,
    }


def _fmt_opt_short(o: PlanOption) -> str:
    tag = o.source + ("/adj" if o.adjusted else "")
    return f"{o.key}: [{tag}] {o.label} ({_fmt_set(o.sets, o.reps, o.weight, o.unit)})"


def main() -> None:
    if not llm.available():
        raise SystemExit(f"LLM not reachable ({LLM_MODEL}): start Ollama first")

    scenario_records: list[dict] = []
    csv_rows: list[dict] = []

    for sid, expected_rule, ex_id, history in SCENARIOS:
        plan = next_session(ex_id, history)
        assert plan.rule == expected_rule, f"{sid}: expected {expected_rule}, got {plan.rule}"
        plan.exercise_name = name_of(ex_id)
        plan.explanation = template(plan)

        user_prompt = _build_user_prompt(plan)
        raw_text: str | None = None
        error_msg: str | None = None
        raw_proposals = []
        valid_json = False

        t0 = time.perf_counter()
        try:
            raw_text = llm.chat(
                OPTIONS_SYSTEM,
                user_prompt,
                json_schema=_Proposals.model_json_schema(),
                temperature=TEMPERATURE,
            )
            raw_proposals = _Proposals.model_validate(json.loads(raw_text)).options
            valid_json = True
        except (httpx.HTTPError, ValueError, ValidationError) as e:
            error_msg = f"{type(e).__name__}: {e}"
        secs = round(time.perf_counter() - t0, 3)

        std = standard_option(plan)
        options: list[PlanOption] = [std]
        proposal_records: list[dict] = []

        for idx, p in enumerate(raw_proposals[: MAX_OPTIONS - 1]):
            cleaned_label = re.sub(r"\s+", " ", p.label).strip()[:40] or "Alternative"
            raw_why = p.why.strip()
            raw_opt = PlanOption(
                key="",
                label=cleaned_label,
                sets=p.sets,
                reps=p.reps,
                weight=p.weight,
                unit=plan.unit,
                focus=p.focus,
                why=raw_why,
                source="qwen",
            )
            guarded = guard(raw_opt, plan)

            # Check whether deduplication drops this guarded proposal (exact `build_options` logic).
            if len(options) < MAX_OPTIONS and not any(_same(guarded, o) for o in options):
                options.append(guarded)
                dropped_duplicate = False
            else:
                dropped_duplicate = True

            violations = _check_raw_violations(p.sets, p.reps, p.weight, plan)
            why_failed_check = not _why_ok(guarded.model_copy(update={"why": raw_why}), plan)
            numbers_adjusted = bool(guarded.adjusted)
            why_replaced = guarded.why != raw_why
            label_replaced = guarded.label != cleaned_label
            raw_focus_clean = (p.focus or "").strip() or None
            focus_dropped = raw_focus_clean is not None and guarded.focus is None

            proposal_records.append({
                "index": idx,
                "raw": {
                    "label": p.label,
                    "cleaned_label": cleaned_label,
                    "sets": p.sets,
                    "reps": p.reps,
                    "weight": p.weight,
                    "focus": p.focus,
                    "why": p.why,
                },
                "guarded": {
                    "label": guarded.label,
                    "sets": guarded.sets,
                    "reps": guarded.reps,
                    "weight": guarded.weight,
                    "focus": guarded.focus,
                    "why": guarded.why,
                    "adjusted": guarded.adjusted,
                },
                "numbers_adjusted": numbers_adjusted,
                "why_replaced": why_replaced,
                "why_failed_check": why_failed_check,
                "label_replaced": label_replaced,
                "focus_dropped": focus_dropped,
                "dropped_duplicate": dropped_duplicate,
                "violations": violations,
                "active_violations": [k for k, v in violations.items() if v],
            })

        # Fill remaining slots up to MAX_OPTIONS with rule alternatives (exact `build_options` logic).
        for alt in rule_alternatives(plan):
            if len(options) >= MAX_OPTIONS:
                break
            if not any(_same(alt, o) for o in options):
                options.append(alt)

        for i, o in enumerate(options):
            o.key = "abc"[i]

        qwen_kept = sum(1 for o in options[1:] if o.source == "qwen")
        rules_fallback = sum(1 for o in options[1:] if o.source == "rules")
        generated_by = "qwen" if any(o.source == "qwen" for o in options) else "rules"

        last = plan.last or {}
        last_str = _fmt_set(last["sets"], last["reps"], last["weight"], plan.unit, last.get("rpe"))
        std_str = _fmt_set(plan.next_sets, plan.next_reps, plan.next_weight, plan.unit)

        scen_violations = sorted({v for pr in proposal_records for v in pr["active_violations"]})
        record = {
            "id": sid,
            "rule": plan.rule,
            "exercise_id": ex_id,
            "exercise_name": plan.exercise_name,
            "unit": plan.unit,
            "last": last,
            "last_formatted": last_str,
            "standard_option": std.model_dump(),
            "standard_formatted": std_str,
            "user_prompt": user_prompt,
            "seconds": secs,
            "valid_json": valid_json,
            "error": error_msg,
            "raw_count": len(raw_proposals),
            "proposals": proposal_records,
            "final_options": [o.model_dump() for o in options],
            "final_options_count": len(options),
            "qwen_kept": qwen_kept,
            "rules_fallback": rules_fallback,
            "generated_by": generated_by,
        }
        scenario_records.append(record)

        csv_rows.append({
            "id": sid,
            "rule": plan.rule,
            "exercise": plan.exercise_name or ex_id,
            "last": last_str,
            "standard_next": std_str,
            "seconds": secs,
            "valid_json": valid_json,
            "raw_count": len(raw_proposals),
            "qwen_evaluated": len(proposal_records),
            "qwen_adjusted": sum(pr["numbers_adjusted"] for pr in proposal_records),
            "qwen_unadjusted": sum(not pr["numbers_adjusted"] for pr in proposal_records),
            "why_replaced": sum(pr["why_replaced"] for pr in proposal_records),
            "label_replaced": sum(pr["label_replaced"] for pr in proposal_records),
            "dropped_duplicate": sum(pr["dropped_duplicate"] for pr in proposal_records),
            "final_options_count": len(options),
            "qwen_kept": qwen_kept,
            "rules_fallback": rules_fallback,
            "generated_by": generated_by,
            "violations": "; ".join(scen_violations),
            "final_options_summary": " | ".join(_fmt_opt_short(o) for o in options),
        })

        print(
            f"\n[{sid}] {plan.rule} | {plan.exercise_name}: {last_str} -> std {std_str} "
            f"({secs:.2f}s, valid_json={valid_json}, raw={len(raw_proposals)}, kept_qwen={qwen_kept}, rules_fb={rules_fallback})"
        )
        if error_msg:
            print(f"  ERROR: {error_msg}")
        for pr in proposal_records:
            r, g = pr["raw"], pr["guarded"]
            flags = []
            if pr["numbers_adjusted"]:
                flags.append("ADJUSTED")
            if pr["why_replaced"]:
                flags.append("WHY_REPLACED")
            if pr["label_replaced"]:
                flags.append("LABEL_REPLACED")
            if pr["dropped_duplicate"]:
                flags.append("DROPPED_DUP")
            if pr["active_violations"]:
                flags.append("VIOL:" + ",".join(pr["active_violations"]))
            flag_str = f" [{' | '.join(flags)}]" if flags else " [CLEAN]"
            print(
                f"  P{pr['index'] + 1} raw:     '{r['label']}' {_fmt_set(r['sets'], r['reps'], r['weight'], plan.unit)} "
                f"focus={r['focus']!r}{flag_str}"
            )
            if pr["numbers_adjusted"] or pr["label_replaced"] or pr["why_replaced"]:
                print(
                    f"     guarded: '{g['label']}' {_fmt_set(g['sets'], g['reps'], g['weight'], plan.unit)} "
                    f"focus={g['focus']!r}"
                )

    # Aggregate statistics
    all_proposals = [pr for s in scenario_records for pr in s["proposals"]]
    n_scen = len(scenario_records)
    n_eval = len(all_proposals)
    latencies = sorted(s["seconds"] for s in scenario_records)

    def _agg_violations(props: list[dict]) -> dict[str, int]:
        return {k: sum(1 for pr in props if pr["violations"][k]) for k in VIOLATION_KEYS}

    summary = {
        "scenarios": n_scen,
        "valid_json_count": sum(s["valid_json"] for s in scenario_records),
        "valid_json_rate": round(sum(s["valid_json"] for s in scenario_records) / n_scen, 4) if n_scen else 0.0,
        "total_raw_proposals_returned": sum(s["raw_count"] for s in scenario_records),
        "total_proposals_evaluated": n_eval,
        "numbers_adjusted_count": sum(pr["numbers_adjusted"] for pr in all_proposals),
        "numbers_adjusted_rate": round(sum(pr["numbers_adjusted"] for pr in all_proposals) / n_eval, 4) if n_eval else 0.0,
        "unadjusted_count": sum(not pr["numbers_adjusted"] for pr in all_proposals),
        "unadjusted_rate": round(sum(not pr["numbers_adjusted"] for pr in all_proposals) / n_eval, 4) if n_eval else 0.0,
        "why_replaced_count": sum(pr["why_replaced"] for pr in all_proposals),
        "why_replaced_rate": round(sum(pr["why_replaced"] for pr in all_proposals) / n_eval, 4) if n_eval else 0.0,
        "why_replaced_without_number_change": sum(
            pr["why_replaced"] and not pr["numbers_adjusted"] for pr in all_proposals
        ),
        "label_replaced_count": sum(pr["label_replaced"] for pr in all_proposals),
        "label_replaced_rate": round(sum(pr["label_replaced"] for pr in all_proposals) / n_eval, 4) if n_eval else 0.0,
        "focus_dropped_count": sum(pr["focus_dropped"] for pr in all_proposals),
        "dropped_duplicate_count": sum(pr["dropped_duplicate"] for pr in all_proposals),
        "dropped_duplicate_rate": round(sum(pr["dropped_duplicate"] for pr in all_proposals) / n_eval, 4) if n_eval else 0.0,
        "kept_qwen_options": sum(s["qwen_kept"] for s in scenario_records),
        "kept_qwen_unadjusted": sum(
            not pr["numbers_adjusted"] and not pr["dropped_duplicate"] for pr in all_proposals
        ),
        "kept_qwen_adjusted": sum(
            pr["numbers_adjusted"] and not pr["dropped_duplicate"] for pr in all_proposals
        ),
        "total_rules_fallback_options": sum(s["rules_fallback"] for s in scenario_records),
        "scenarios_generated_by_qwen": sum(s["generated_by"] == "qwen" for s in scenario_records),
        "scenarios_with_2_qwen": sum(s["qwen_kept"] == 2 for s in scenario_records),
        "scenarios_with_1_qwen": sum(s["qwen_kept"] == 1 for s in scenario_records),
        "scenarios_with_0_qwen": sum(s["qwen_kept"] == 0 for s in scenario_records),
        "final_options_count_dist": dict(sorted(Counter(str(s["final_options_count"]) for s in scenario_records).items())),
        "latency_seconds": {
            "median": round(statistics.median(latencies), 3) if latencies else 0.0,
            "mean": round(statistics.mean(latencies), 3) if latencies else 0.0,
            "min": latencies[0] if latencies else 0.0,
            "max": latencies[-1] if latencies else 0.0,
        },
        "violation_counts": _agg_violations(all_proposals),
    }

    by_rule_groups: dict[str, list[dict]] = defaultdict(list)
    for s in scenario_records:
        by_rule_groups[s["rule"]].append(s)

    by_rule: dict[str, dict] = {}
    for rule, group in sorted(by_rule_groups.items()):
        props = [pr for s in group for pr in s["proposals"]]
        by_rule[rule] = {
            "scenarios": len(group),
            "valid_json": sum(s["valid_json"] for s in group),
            "proposals_evaluated": len(props),
            "numbers_adjusted": sum(pr["numbers_adjusted"] for pr in props),
            "unadjusted": sum(not pr["numbers_adjusted"] for pr in props),
            "why_replaced": sum(pr["why_replaced"] for pr in props),
            "label_replaced": sum(pr["label_replaced"] for pr in props),
            "dropped_duplicate": sum(pr["dropped_duplicate"] for pr in props),
            "qwen_kept": sum(s["qwen_kept"] for s in group),
            "rules_fallback": sum(s["rules_fallback"] for s in group),
            "generated_by_qwen": sum(s["generated_by"] == "qwen" for s in group),
            "violation_counts": _agg_violations(props),
        }

    EVAL_OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    csv_out = EVAL_OUTPUTS_DIR / "options_check.csv"
    with open(csv_out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(csv_rows[0]))
        w.writeheader()
        w.writerows(csv_rows)

    json_out = EVAL_OUTPUTS_DIR / "options_check.json"
    payload = {
        "meta": {
            "model": LLM_MODEL,
            "temperature": TEMPERATURE,
            "think": False,
            "scenarios_count": n_scen,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        },
        "summary": summary,
        "by_rule": by_rule,
        "scenarios": scenario_records,
    }
    json_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # Concise stdout summary
    print(f"\n=== Summary ({LLM_MODEL}, T={TEMPERATURE}, {n_scen} scenarios, median {summary['latency_seconds']['median']:.2f}s) ===")
    print(f"  Valid JSON:            {summary['valid_json_count']}/{n_scen}")
    print(f"  Raw proposals eval'd:  {n_eval} (returned {summary['total_raw_proposals_returned']})")
    print(f"  Numbers adjusted:      {summary['numbers_adjusted_count']}/{n_eval} ({summary['numbers_adjusted_rate']*100:.1f}%)")
    print(f"  Why replaced:          {summary['why_replaced_count']}/{n_eval} (without num change: {summary['why_replaced_without_number_change']})")
    print(f"  Label replaced:        {summary['label_replaced_count']}/{n_eval}")
    print(f"  Dropped as duplicate:  {summary['dropped_duplicate_count']}/{n_eval}")
    print(f"  Final Qwen kept:       {summary['kept_qwen_options']} (unadj={summary['kept_qwen_unadjusted']}, adj={summary['kept_qwen_adjusted']})")
    print(f"  Rules fallback filled: {summary['total_rules_fallback_options']} | generated_by='qwen': {summary['scenarios_generated_by_qwen']}/{n_scen}")
    print(f"  Final option counts:   {summary['final_options_count_dist']}")
    print("  Violations on raw proposals:")
    for k, v in summary["violation_counts"].items():
        if v:
            print(f"    {k}: {v}")
    print("  By rule:")
    for rule, stats in by_rule.items():
        print(
            f"    {rule:20s} eval={stats['proposals_evaluated']} adj={stats['numbers_adjusted']} "
            f"dup={stats['dropped_duplicate']} kept_qwen={stats['qwen_kept']} fb={stats['rules_fallback']}"
        )
    print(f"\nSaved:\n  {csv_out}\n  {json_out}")


if __name__ == "__main__":
    main()
