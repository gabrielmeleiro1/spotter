"""Plan options: the model proposes, the rules check, the lifter decides.

For the next session of a lift the lifter gets up to three options to pick from, or to decline:
  a. the standard step from planner.rules (with its explanation), and
  b, c. two alternatives written by Qwen (a heavier day, an extra set, a technique day with a focus cue...).

Every number Qwen proposes goes through `guard`, which holds it to the same caution as the rules: at most one
plate step heavier than last time, never heavier after a near-failure session, at most one set more or fewer
and one more rep per set, no extra reps or sets on a heavier day, and none at the same weight after a near-failure
session. A changed option is marked `adjusted` and gets
a plain sentence instead of the model's reason, which may quote the old numbers. When Qwen is off, fails, or
gives nothing usable, the alternatives come from fixed rules instead, so the lifter always has a choice and
the evaluation always records where each option came from.
"""
import json
import logging
import re

import httpx
from pydantic import BaseModel, Field, ValidationError

from ..llm import client as llm
from ..llm.checks import _CODE_NAME, _WEIGHT
from ..llm.prompts import OPTIONS_SYSTEM
from ..schemas import PlanOption, PlanSuggestion
from .rules import GRIND_RPE, INCREMENT, RULES, _round_to_plate

log = logging.getLogger(__name__)

MAX_OPTIONS = 3
MAX_SETS = 10
MAX_REPS = 30
LIGHTEST = 0.8  # an option may drop to 80% of last time's weight, no lower
WHY_MAX_WORDS = 30
FOCUS_MAX_WORDS = 8
TEMPERATURE = 0.7  # some variety between alternatives; the offer is stored, so a reload shows the same ones
# Rules after which the weight must not go up, whatever the model says.
NO_HEAVIER_RULES = {"hold_after_grind", "deload", "repeat_missed"}


class _Proposal(BaseModel):
    label: str = Field(description="At most 3 words, e.g. 'Heavy triple'")
    sets: int
    reps: int
    weight: float | None = Field(description="In the lifter's unit; null for a bodyweight lift")
    focus: str | None = Field(description="Optional technique cue, e.g. 'pause at the bottom', or null")
    why: str = Field(description="One sentence, at most 25 words")


class _Proposals(BaseModel):
    options: list[_Proposal]


def _fmt_w(w: float | None, unit: str) -> str:
    return "bodyweight" if w is None else f"{w:g} {unit}"


def _same(a: PlanOption, b: PlanOption) -> bool:
    return (a.sets, a.reps, a.weight) == (b.sets, b.reps, b.weight)


def standard_option(plan: PlanSuggestion) -> PlanOption:
    """Option a: the rules' own next step, with the explanation already written for it."""
    return PlanOption(key="a", label="Standard step", sets=plan.next_sets, reps=plan.next_reps,
                      weight=plan.next_weight, unit=plan.unit, why=plan.explanation, source="rules")


def guard(opt: PlanOption, plan: PlanSuggestion) -> PlanOption:
    """Hold a proposed option to the rules' caution. Returns a copy; `adjusted` says whether anything changed."""
    last = plan.last or {}
    last_sets, last_reps, last_w = last.get("sets") or plan.next_sets, last.get("reps") or plan.next_reps, last.get("weight")
    unit = plan.unit
    sets, reps, weight = opt.sets, opt.reps, opt.weight

    sets = max(1, last_sets - 1, min(sets, last_sets + 1, MAX_SETS))  # one set more or fewer than last time, at most
    reps = max(1, min(reps, last_reps + 1, MAX_REPS))
    hard = (last.get("rpe") or 0) >= GRIND_RPE or plan.rule in NO_HEAVIER_RULES
    if last_w is None:
        weight = None  # bodyweight lift: no load to add
        if hard:  # after a near-failure session, no more work than last time
            sets, reps = min(sets, last_sets), min(reps, last_reps)
    else:
        if weight is None or weight <= 0:
            weight = last_w
        top = last_w + INCREMENT.get(unit, 2.5)
        if hard:
            top = min(top, plan.next_weight if plan.next_weight is not None else last_w)
        rounded = _round_to_plate(min(max(weight, last_w * LIGHTEST), top), unit)
        weight = min(rounded, top)
        # A heavier day adds load only, not reps or sets as well; after a near-failure session the same
        # weight gets no extra reps or sets either. Only a lighter day may add a little volume.
        if weight > last_w or (hard and weight >= last_w):
            sets, reps = min(sets, last_sets), min(reps, last_reps)

    changed = (sets, reps, weight) != (opt.sets, opt.reps, opt.weight)
    focus = re.sub(r"^(?:\s*(?:focus(?: cue)?|cue)\s*:)+\s*", "", opt.focus or "", flags=re.I).strip() or None
    if focus and (len(focus.split()) > FOCUS_MAX_WORDS or _WEIGHT.search(focus) or _CODE_NAME.search(focus)):
        focus = None
    out = opt.model_copy(update={"sets": sets, "reps": reps, "weight": weight, "focus": focus,
                                 "adjusted": opt.adjusted or changed})
    if changed or not _why_ok(out, plan):
        out.why = _plain_why(out, plan)
    if not _label_ok(out, plan):
        out.label = _plain_label(out, plan)
    return out


def _label_ok(opt: PlanOption, plan: PlanSuggestion) -> bool:
    """A label's direction words must still be true of the numbers, e.g. after the guard trimmed them:
    'heavy' needs more weight than last time, 'light' less than the standard step, and 'more', 'extra' or
    'volume' more sets or reps than last time."""
    last = plan.last or {}
    label = opt.label.lower()
    lw = last.get("weight")
    if "heav" in label and not (opt.weight is not None and lw is not None and opt.weight > lw):
        return False
    std = plan.next_weight if plan.next_weight is not None else lw
    if "light" in label and not (opt.weight is not None and std is not None and opt.weight < std):
        return False
    if re.search(r"\b(more|extra|volume|add)", label) and not (
            opt.sets > (last.get("sets") or opt.sets) or opt.reps > (last.get("reps") or opt.reps)):
        return False
    return True


def _plain_label(opt: PlanOption, plan: PlanSuggestion) -> str:
    """A short label from what the option changes against last time."""
    last = plan.last or {}
    lw, ls, lr = last.get("weight"), last.get("sets"), last.get("reps")
    if opt.weight is not None and lw is not None and opt.weight != lw:
        return "Heavier day" if opt.weight > lw else "Lighter day"
    if ls and opt.sets != ls:
        return "Extra set" if opt.sets > ls else "Fewer sets"
    if lr and opt.reps != lr:
        return "One more rep" if opt.reps > lr else "Fewer reps"
    return "Same as last time"


def _why_ok(opt: PlanOption, plan: PlanSuggestion) -> bool:
    """The model's reason may be shown: short, no code names, and any weight it writes is a real one."""
    text = opt.why.strip()
    if not text or len(text.split()) > WHY_MAX_WORDS or _CODE_NAME.search(text):
        return False
    last_w = (plan.last or {}).get("weight")
    ok = {w for w in (opt.weight, last_w) if w is not None}
    if opt.weight is not None and last_w is not None:
        ok.add(round(abs(opt.weight - last_w), 2))
    return all(float(x) in ok for x in _WEIGHT.findall(text))


def _plain_why(opt: PlanOption, plan: PlanSuggestion) -> str:
    """A fixed sentence that describes the option against last time. The card already shows the numbers and
    the focus cue, so this only says what changes, and whether the rules trimmed Qwen's numbers."""
    last = plan.last or {}
    lw = last.get("weight")
    bits = []
    if opt.weight is not None and lw is not None and opt.weight != lw:
        bits.append(f"{'heavier' if opt.weight > lw else 'lighter'} than last time ({_fmt_w(lw, plan.unit)})")
    if last.get("sets") and opt.sets != last["sets"]:
        bits.append("one more set" if opt.sets > last["sets"] else "fewer sets")
    if last.get("reps") and opt.reps != last["reps"]:
        bits.append(f"{'more' if opt.reps > last['reps'] else 'fewer'} reps per set")
    text = (", ".join(bits) if bits else "the same numbers as last time")
    text = text[0].upper() + text[1:] + "."
    if opt.source == "qwen" and opt.adjusted:
        text += " Qwen's idea, with the numbers kept to a safe step."
    return text


def rule_alternatives(plan: PlanSuggestion) -> list[PlanOption]:
    """Alternatives without the model: repeat last time, and a lighter day with a little more volume."""
    last = plan.last or {}
    sets, reps, w = last.get("sets") or plan.next_sets, last.get("reps") or plan.next_reps, last.get("weight")
    alts = [PlanOption(key="", label="Repeat last time", sets=sets, reps=reps, weight=w, unit=plan.unit,
                       focus="smoother reps than last time", source="rules")]
    if w is None:
        alts.append(PlanOption(key="", label="Extra set", sets=sets + 1, reps=reps, weight=None, unit=plan.unit,
                               source="rules"))
    else:
        alts.append(PlanOption(key="", label="Lighter technique day", sets=sets, reps=reps + 1,
                               weight=_round_to_plate(w * 0.9, plan.unit), unit=plan.unit,
                               focus="slow lowering, 3 seconds down", source="rules"))
    return [guard(a, plan) for a in alts]


def qwen_alternatives(plan: PlanSuggestion) -> list[PlanOption]:
    """Ask Qwen for alternatives, then guard each one. Empty if the model is off, fails or returns junk."""
    if not llm.available():
        return []
    last = plan.last or {}
    user = (
        f"Lift: {plan.exercise_name or plan.exercise_id}. Unit: {plan.unit}. "
        f"Last session: {last.get('sets')} sets of {last.get('reps')} at {_fmt_w(last.get('weight'), plan.unit)}"
        f"{', RPE ' + format(last['rpe'], 'g') if last.get('rpe') else ''}"
        f"{', note: ' + last['notes'] if last.get('notes') else ''}. "
        f"Standard next step ({RULES.get(plan.rule, plan.rule)}): {plan.next_sets} sets of {plan.next_reps} at "
        f"{_fmt_w(plan.next_weight, plan.unit)}. Smallest plate step: {INCREMENT.get(plan.unit, 2.5):g} {plan.unit}."
    )
    try:
        raw = llm.chat(OPTIONS_SYSTEM, user, json_schema=_Proposals.model_json_schema(), temperature=TEMPERATURE)
        proposals = _Proposals.model_validate(json.loads(raw)).options
    except (httpx.HTTPError, ValueError, ValidationError) as e:
        log.warning("Plan options from Qwen failed, using rule alternatives: %s", e)
        return []
    out = []
    for p in proposals[: MAX_OPTIONS - 1]:
        label = re.sub(r"\s+", " ", p.label).strip()[:40] or "Alternative"
        out.append(guard(PlanOption(key="", label=label, sets=p.sets, reps=p.reps, weight=p.weight, unit=plan.unit,
                                    focus=p.focus, why=p.why.strip(), source="qwen"), plan))
    return out


def build_options(plan: PlanSuggestion) -> tuple[list[PlanOption], str]:
    """The options to offer, and 'qwen' if any came from the model, else 'rules'. Options that end up with the
    same numbers as one before them are dropped; rule alternatives fill the gaps up to MAX_OPTIONS."""
    options = [standard_option(plan)]
    for alt in qwen_alternatives(plan) + rule_alternatives(plan):
        if len(options) >= MAX_OPTIONS:
            break
        if not any(_same(alt, o) for o in options):
            options.append(alt)
    for i, o in enumerate(options):
        o.key = "abc"[i]
    generated_by = "qwen" if any(o.source == "qwen" for o in options) else "rules"
    return options, generated_by
