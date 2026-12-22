"""The app only shows an LLM explanation that passes the automatic checks; otherwise it uses the template."""
import pytest

from backend.app.llm import checks, explainer
from backend.app.planner.rules import next_session
from backend.app.schemas import SetEntry


def bench_add_rep():
    # 3x6 at 60 kg -> add_rep: 3x7 at 60 kg (the case where Qwen wrote "the top of the 6kg range")
    plan = next_session("Barbell_Bench_Press_-_Medium_Grip",
                        [SetEntry(exercise="bench", sets=3, reps=6, weight=60)])
    plan.exercise_name = "Bench press"
    return plan


def squat_add_weight():
    plan = next_session("Barbell_Squat", [SetEntry(exercise="squat", sets=4, reps=8, weight=80, rpe=8)])
    plan.exercise_name = "Back squat"
    return plan


@pytest.mark.parametrize("text,safe", [
    ("You got all 6 reps at 60 kg, so stay at 60 kg and aim for 7 reps per set.", True),
    ("You added a rep because your last set hit the top of the 6kg range.", False),   # rep count used as a weight
    ("Great work, add 5 kg next time and do 7 reps.", False),                           # invented number
    ("Same weight, one more rep. " * 12, False),                                        # far too long
])
def test_bench_checks(text, safe):
    assert checks.is_safe_to_show(checks.check_explanation(bench_add_rep(), text)) is safe


def test_weight_change_may_be_written_with_unit():
    plan = squat_add_weight()  # 80 -> 82.5 kg
    c = checks.check_explanation(plan, "You hit 8 reps at 80 kg with reps to spare, so add 2.5 kg: 82.5 kg for 5.")
    assert c["ok_weights"] and c["ok_no_invented_nums"]


@pytest.fixture
def llm(monkeypatch):
    """Pretend Ollama is up and answers with whatever the test puts in reply['text']."""
    reply = {"text": "", "calls": 0}

    def fake_chat(system, user, json_schema=None):
        reply["calls"] += 1
        return reply["text"]

    monkeypatch.setattr(explainer, "available", lambda: True)
    monkeypatch.setattr(explainer, "chat", fake_chat)
    explainer._cache.clear()
    yield reply
    explainer._cache.clear()


def test_good_answer_is_shown(llm):
    llm["text"] = "You got all 6 reps at 60 kg, so stay there and aim for 7 reps per set."
    assert explainer.explain(bench_add_rep()) == (llm["text"], "llm")


def test_bad_answer_falls_back_to_template_and_is_cached(llm):
    plan = bench_add_rep()
    llm["text"] = "You added a rep because your last set hit the top of the 6kg range."
    text, source = explainer.explain(plan, cache_key="k")
    assert source == "template" and text == explainer.template(plan)
    explainer.explain(plan, cache_key="k")
    assert llm["calls"] == 1  # the rejected answer is not asked for again


def test_eval_can_score_raw_output(llm):
    llm["text"] = "You added a rep because your last set hit the top of the 6kg range."
    assert explainer.explain(bench_add_rep(), check=False) == (llm["text"], "llm")


def test_code_names_are_not_shown():
    plan = bench_add_rep()
    leaked = 'Your last session used the "add_rep" rule, so do one more rep.'
    c = checks.check_explanation(plan, leaked)
    assert not c["ok_plain_words"] and c["code_names"] == "add_rep"
    assert not checks.is_safe_to_show(c)
    assert checks.check_explanation(plan, "Reps to spare, so do one more rep next time.")["ok_plain_words"]


def test_api_sets_defaults_to_template_when_llm_explanations_disabled(tmp_path, monkeypatch, llm):
    from fastapi.testclient import TestClient
    from sqlmodel import create_engine

    from backend.app import main, stt
    from backend.app.db import database
    from backend.app.exercises import matcher

    assert main.USE_LLM_EXPLANATIONS is False
    llm["text"] = "You got all 6 reps at 60 kg, so stay there and aim for 7 reps per set."
    eng = create_engine(f"sqlite:///{(tmp_path / 'exp.db').as_posix()}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(stt, "available", lambda: False)
    database.init_db()
    matcher.invalidate_cache()
    try:
        with TestClient(main.app) as client:
            uid = client.post("/api/users", json={"name": "Test"}).json()["id"]
            res = client.post("/api/sets", json={
                "user_id": uid, "exercise_id": "Barbell_Bench_Press_-_Medium_Grip",
                "exercise_spoken": "bench", "sets": 3, "reps": 6, "weight": 60,
            }).json()
        assert res["plan"]["explained_by"] == "template"
        assert res["plan"]["explanation"] == explainer.template(bench_add_rep())
        assert llm["calls"] == 0
    finally:
        matcher.invalidate_cache()
        eng.dispose()
