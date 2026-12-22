"""Plan options (Qwen proposes, rules check, lifter picks or declines) and the acceptance counts."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import create_engine

from backend.app import stt
from backend.app.db import database
from backend.app.exercises import matcher
from backend.app.llm import client as llm
from backend.app.llm import explainer
from backend.app.main import app
from backend.app.planner import options
from backend.app.planner.rules import next_session
from backend.app.schemas import PlanOption, SetEntry


def plan_for(sets, reps, weight, rpe=None, unit="kg"):
    p = next_session("Barbell_Squat", [SetEntry(exercise="squat", sets=sets, reps=reps, weight=weight, unit=unit, rpe=rpe)])
    p.exercise_name, p.explanation = "Back squat", "rules reason"
    return p


def opt(sets, reps, weight, why="", focus=None):
    return PlanOption(key="", label="x", sets=sets, reps=reps, weight=weight, why=why, focus=focus, source="qwen")


# ---------- guard: the rules hold every proposed number ----------

def test_guard_caps_a_big_jump_to_one_plate_and_no_extra_reps():
    g = options.guard(opt(5, 8, 100, why="Go for 100 kg!"), plan_for(4, 6, 80, rpe=8))
    assert (g.sets, g.reps, g.weight) == (4, 6, 82.5)  # one step up, and no more sets or reps on a heavier day
    assert g.adjusted and "100" not in g.why


def test_guard_no_heavier_after_a_grind():
    g = options.guard(opt(4, 3, 85), plan_for(4, 5, 80, rpe=10))
    assert g.weight == 80 and g.adjusted


def test_guard_rounding_never_exceeds_cap_after_grind():
    p = plan_for(4, 5, 62, rpe=9.5)
    assert options.guard(opt(4, 5, 62), p).weight == 62
    assert options.rule_alternatives(p)[0].weight == 62


def test_guard_no_extra_reps_at_the_same_weight_after_a_grind():
    p = plan_for(3, 4, 62.5, rpe=9.5)
    g = options.guard(opt(3, 5, 62.5), p)
    assert (g.sets, g.reps, g.weight) == (3, 4, 62.5) and g.adjusted
    lighter = options.guard(opt(3, 5, 55), p)
    assert (lighter.sets, lighter.reps, lighter.weight) == (3, 5, 55)  # a lighter day may add a rep


def test_guard_relabels_when_the_label_no_longer_fits():
    p = plan_for(5, 3, 85, rpe=10)
    trimmed = options.guard(opt(4, 3, 87.5).model_copy(update={"label": "Heavier Volume"}), p)
    assert trimmed.weight == 85 and trimmed.label == "Fewer sets"
    kept = options.guard(opt(5, 2, 85).model_copy(update={"label": "Focus Technique"}), p)
    assert kept.label == "Focus Technique"


def test_guard_drops_at_most_one_set_and_cleans_the_focus_cue():
    g = options.guard(opt(1, 8, 60, focus="Focus cue: slow lowering"), plan_for(3, 8, 60, rpe=6.5))
    assert g.sets == 2 and g.adjusted
    assert g.focus == "slow lowering"


def test_guard_floors_weight_and_rounds_to_plates():
    g = options.guard(opt(4, 6, 31), plan_for(4, 6, 80, rpe=7))
    assert g.weight == 65  # 80% of 80 is 64, rounded to the nearest 2.5


def test_guard_keeps_a_sensible_option_and_its_reason():
    g = options.guard(opt(5, 6, 80, why="An extra set at 80 kg builds volume.", focus="pause at the bottom"), plan_for(4, 6, 80, rpe=7))
    assert (g.sets, g.reps, g.weight, g.adjusted) == (5, 6, 80, False)
    assert g.why == "An extra set at 80 kg builds volume." and g.focus == "pause at the bottom"


def test_guard_drops_a_reason_that_writes_a_wrong_weight():
    g = options.guard(opt(4, 6, 80, why="Hold 90 kg today."), plan_for(4, 6, 80, rpe=7))
    assert not g.adjusted and "90" not in g.why


def test_guard_bodyweight_has_no_weight():
    p = next_session("Pullups", [SetEntry(exercise="pull ups", sets=3, reps=8, weight=None)])
    p.explanation = "r"
    assert options.guard(opt(3, 9, 20), p).weight is None


# ---------- build_options ----------

def test_options_without_qwen_are_rule_alternatives(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda *a, **k: False)
    opts, by = options.build_options(plan_for(4, 6, 80, rpe=7))
    assert by == "rules" and [o.key for o in opts] == ["a", "b", "c"]
    assert opts[0].label == "Standard step" and (opts[0].sets, opts[0].reps, opts[0].weight) == (4, 7, 80)
    assert all(o.source == "rules" for o in opts)
    assert len({(o.sets, o.reps, o.weight) for o in opts}) == 3


def test_options_with_qwen_are_guarded_and_deduplicated(monkeypatch):
    reply = {"options": [
        {"label": "Heavy triple", "sets": 5, "reps": 3, "weight": 95, "focus": None, "why": "Feel a heavier bar."},
        {"label": "Same as standard", "sets": 4, "reps": 7, "weight": 80, "focus": None, "why": "dup"},
    ]}
    monkeypatch.setattr(llm, "available", lambda *a, **k: True)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: json.dumps(reply))
    opts, by = options.build_options(plan_for(4, 6, 80, rpe=7))
    assert by == "qwen"
    heavy = opts[1]
    assert heavy.source == "qwen" and heavy.label == "Heavy triple" and (heavy.sets, heavy.reps, heavy.weight) == (4, 3, 82.5)
    assert heavy.adjusted
    assert opts[2].source == "rules"  # the duplicate of the standard step was dropped and a rule option filled in


def test_options_survive_junk_from_qwen(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda *a, **k: True)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: "not json")
    opts, by = options.build_options(plan_for(4, 6, 80, rpe=7))
    assert by == "rules" and len(opts) == 3


# ---------- API: offer, pick, decline, stats ----------

@pytest.fixture
def client(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{(tmp_path / 'p.db').as_posix()}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(stt, "available", lambda: False)
    monkeypatch.setattr(explainer, "available", lambda: False)
    monkeypatch.setattr(llm, "available", lambda *a, **k: False)
    database.init_db()
    matcher.invalidate_cache()
    with TestClient(app) as c:
        yield c
    matcher.invalidate_cache()
    eng.dispose()


def log(client, uid, sets, reps, weight, rpe=7):
    return client.post("/api/sets", json={"user_id": uid, "exercise_id": "Barbell_Squat", "exercise_spoken": "squat",
                                          "sets": sets, "reps": reps, "weight": weight, "rpe": rpe}).json()


def test_pick_an_option_sets_the_next_plan_and_is_counted(client):
    uid = client.post("/api/users", json={"name": "Ana"}).json()["id"]
    log(client, uid, 4, 6, 80)
    offer = client.get(f"/api/users/{uid}/plan/Barbell_Squat/options").json()
    assert offer["decision"] == "pending" and len(offer["options"]) == 3
    assert client.get(f"/api/users/{uid}/plan/Barbell_Squat/options").json()["id"] == offer["id"]  # stored, not remade

    lighter = next(o for o in offer["options"] if o["key"] == "c")
    plan = client.post(f"/api/plan-offers/{offer['id']}/choice", json={"chosen_key": "c"}).json()
    assert (plan["next_sets"], plan["next_reps"], plan["next_weight"]) == (lighter["sets"], lighter["reps"], lighter["weight"])
    assert plan["choice"]["decision"] == "accepted" and plan["rule"] == "chosen_option"
    assert client.get(f"/api/users/{uid}/plan/Barbell_Squat").json()["next_weight"] == lighter["weight"]

    log(client, uid, lighter["sets"], lighter["reps"], lighter["weight"])  # the lifter does what they picked
    pc = client.get(f"/api/users/{uid}/stats").json()["plan_choices"]
    assert (pc["offers"], pc["accepted"], pc["declined"], pc["accepted_rules"], pc["acceptance_rate"]) == (1, 1, 0, 1, 1.0)
    assert (pc["follow_checked"], pc["followed"]) == (1, 1)


def test_decline_keeps_the_rules_plan_and_counts_as_declined(client):
    uid = client.post("/api/users", json={"name": "Bo"}).json()["id"]
    log(client, uid, 4, 6, 80)
    offer = client.get(f"/api/users/{uid}/plan/Barbell_Squat/options").json()
    plan = client.post(f"/api/plan-offers/{offer['id']}/choice", json={"chosen_key": None}).json()
    assert plan["choice"]["decision"] == "declined" and (plan["next_reps"], plan["next_weight"]) == (7, 80)
    assert client.post(f"/api/plan-offers/{offer['id']}/choice", json={"chosen_key": "z"}).status_code == 400

    log(client, uid, 4, 7, 80)  # a new session gets a new offer; this one stays unanswered
    client.get(f"/api/users/{uid}/plan/Barbell_Squat/options")
    pc = client.get(f"/api/users/{uid}/stats").json()["plan_choices"]
    assert (pc["offers"], pc["declined"], pc["no_answer"], pc["acceptance_rate"]) == (2, 1, 1, 0.0)


def test_deleting_the_set_unlinks_its_offer(client):
    uid = client.post("/api/users", json={"name": "Cy"}).json()["id"]
    saved = log(client, uid, 4, 6, 80)
    offer = client.get(f"/api/users/{uid}/plan/Barbell_Squat/options").json()
    client.post(f"/api/plan-offers/{offer['id']}/choice", json={"chosen_key": "a"})
    client.delete(f"/api/sets/{saved['set']['id']}")
    assert client.post(f"/api/plan-offers/{offer['id']}/choice", json={"chosen_key": "b"}).status_code == 409
    log(client, uid, 4, 6, 80)  # may reuse the deleted id: must get a fresh offer, not the old answer
    fresh = client.get(f"/api/users/{uid}/plan/Barbell_Squat/options").json()
    assert fresh["id"] != offer["id"] and fresh["decision"] == "pending"
    assert client.get(f"/api/users/{uid}/stats").json()["plan_choices"]["accepted"] == 1  # still counted


def test_eval_script_counts_the_same(client, tmp_path):
    from eval import plan_acceptance
    uid = client.post("/api/users", json={"name": "Di"}).json()["id"]
    log(client, uid, 4, 6, 80)
    offer = client.get(f"/api/users/{uid}/plan/Barbell_Squat/options").json()
    client.post(f"/api/plan-offers/{offer['id']}/choice", json={"chosen_key": "b"})
    result = plan_acceptance.run(tmp_path / "p.db", exclude=set())
    assert result["overall"]["accepted"] == 1 and result["per_lifter"]["Di"]["acceptance_rate"] == 1.0
