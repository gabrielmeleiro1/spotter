"""Evaluation helpers and the labelled script. No model needed."""
import pytest

from backend.app.exercises.matcher import by_id, name_of
from backend.app.llm.explainer import template
from backend.app.planner.rules import PER_SET_RULES, RULES, next_session
from backend.app.schemas import SetEntry
from eval.common import compare, load_script, normalise
from eval.explanation_check import SCENARIOS, check_explanation


def test_script_is_complete_and_consistent():
    rows = load_script("every")
    assert len(rows) == 100 and len({r["id"] for r in rows}) == 100
    assert sum(r["split"] == "dev" for r in rows) == 20
    assert len(load_script("test")) == 79 and len(load_script()) == 99  # s056 was never recorded
    for r in rows:
        assert r["label"]["exercise_id"] in by_id(), r["id"]
        SetEntry(exercise="x", **{k: v for k, v in r["label"].items() if k != "exercise_id"})  # valid ranges


@pytest.mark.parametrize("ref,hyp", [
    ("Squats, four sets of five at eighty kilos.", "squats 4 sets of 5 at 80kg"),
    ("Bench, three by ten at sixty two point five.", "Bench, 3x10 at 62.5."),
    ("Okay so, um, bench press at one hundred and twenty pounds.", "okay so bench press at 120 lbs"),
])
def test_normalise_makes_equivalent_transcripts_equal(ref, hyp):
    assert normalise(ref) == normalise(hyp)


def test_compare_fields():
    label = {"exercise_id": "Barbell_Squat", "sets": 4, "reps": 5, "weight": 80, "unit": "kg", "rpe": 9.5}
    ok = compare(SetEntry(exercise="squats", sets=4, reps=5, weight=80, rpe=9), label)
    assert all(ok.values())  # rpe within tolerance, alias maps to the id
    bad = compare(SetEntry(exercise="bench", sets=4, reps=5, weight=82.5, unit="lb", rpe=None), label)
    assert not bad["exercise"] and not bad["weight"] and not bad["unit"] and not bad["rpe"]
    assert not any(compare(None, label).values())


def test_explanation_scenarios_cover_all_rules():
    seen_rules = set()
    for sid, expected_rule, ex_id, history in SCENARIOS:
        assert ex_id in by_id(), sid
        plan = next_session(ex_id, history)
        assert plan.rule == expected_rule, sid
        plan.exercise_name = name_of(ex_id)
        seen_rules.add(plan.rule)
        checks = check_explanation(plan, template(plan))
        assert checks["ok_words"] and checks["ok_next_weight"] and checks["ok_no_invented_nums"], (sid, checks)
    assert seen_rules == set(RULES) - PER_SET_RULES  # per-set rules are tested in test_planner.py
