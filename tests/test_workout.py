"""End of workout: grouping and totals, the template overview, and POST /api/workouts/end."""
import pytest
from fastapi.testclient import TestClient
from sqlmodel import create_engine

from backend.app import stt
from backend.app.db import database
from backend.app.db.models import LoggedSet
from backend.app.exercises import matcher
from backend.app.llm import explainer
from backend.app.main import app
from backend.app.planner import workout


def row(ex_id, sets, reps, weight, rpe=None, spoken="squat"):
    return LoggedSet(user_id=1, exercise_id=ex_id, exercise_spoken=spoken, sets=sets, reps=reps, weight=weight, rpe=rpe)


def test_group_lifts_keeps_order_and_adds_up():
    rows = [row("Barbell_Squat", 4, 5, 80, 8), row("Pullups", 3, 8, None, spoken="pull ups"),
            row("Barbell_Squat", 1, 3, 90, 9.5), row(None, 3, 10, 12, spoken="cable fly")]
    lifts = workout.group_lifts(rows, lambda i: {"Barbell_Squat": "Back squat", "Pullups": "Pull-up"}.get(i))
    assert [lf.exercise_name for lf in lifts] == ["Back squat", "Pull-up", "cable fly"]
    squat = lifts[0]
    assert (squat.total_sets, squat.total_reps, squat.volume, squat.top_weight, squat.max_rpe) == (5, 23, 1870, 90, 9.5)
    assert lifts[1].volume == 0 and lifts[1].top_weight is None
    assert workout.totals(lifts) == {"lifts": 3, "entries": 4, "sets": 11, "reps": 77, "volume": 2230}


def test_overview_template_groups_by_rule():
    from backend.app.schemas import PlanSuggestion
    lifts = workout.group_lifts([row("Barbell_Squat", 4, 5, 80)], lambda i: "Back squat")
    plans = [PlanSuggestion(exercise_id="a", exercise_name="Back squat", next_sets=4, next_reps=6, next_weight=80, rule="add_rep"),
             PlanSuggestion(exercise_id="b", exercise_name="Bench press", next_sets=3, next_reps=7, next_weight=60, rule="add_rep"),
             PlanSuggestion(exercise_id="c", exercise_name="Deadlift", next_sets=1, next_reps=5, next_weight=140, rule="hold_after_grind")]
    text = workout.overview_template(lifts, plans, "kg")
    assert text == ("1 lift and 4 sets, 1600 kg moved in total. "
                    "Next time: one more rep on Back squat and Bench press; hold the weight on Deadlift.")


@pytest.fixture
def client(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{(tmp_path / 'w.db').as_posix()}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(stt, "available", lambda: False)
    monkeypatch.setattr(explainer, "available", lambda: False)  # templates only, no Ollama needed
    database.init_db()
    matcher.invalidate_cache()
    with TestClient(app) as c:
        yield c
    matcher.invalidate_cache()
    eng.dispose()


def test_end_workout_plans_every_lift(client):
    uid = client.post("/api/users", json={"name": "Ana"}).json()["id"]
    voice = client.post("/api/sessions", json={"user_id": uid, "mode": "voice"}).json()["id"]
    manual = client.post("/api/sessions", json={"user_id": uid, "mode": "manual"}).json()["id"]
    old = client.post("/api/sessions", json={"user_id": uid, "mode": "manual"}).json()["id"]

    def log(session_id, ex_id, sets, reps, weight, rpe=None):
        r = client.post("/api/sets", json={"user_id": uid, "session_id": session_id, "exercise_id": ex_id,
                                           "exercise_spoken": ex_id, "sets": sets, "reps": reps, "weight": weight, "rpe": rpe})
        assert r.status_code == 200

    log(old, "Barbell_Deadlift", 1, 5, 140)  # an earlier workout: not part of this summary
    log(voice, "Barbell_Squat", 4, 8, 80, 8)
    log(manual, "Barbell_Bench_Press_-_Medium_Grip", 3, 6, 60, 9.5)
    log(voice, "Pullups", 3, 8, None)

    r = client.post("/api/workouts/end", json={"user_id": uid, "session_ids": [voice, manual]})
    assert r.status_code == 200
    w = r.json()
    assert [lf["exercise_name"] for lf in w["lifts"]] == ["Back squat", "Bench press", "Pull-up"]
    assert w["totals"] == {"lifts": 3, "entries": 3, "sets": 10, "reps": 74, "volume": 3640}
    nxt = {p["exercise_id"]: (p["rule"], p["next_reps"], p["next_weight"]) for p in w["next_session"]}
    assert nxt == {"Barbell_Squat": ("add_weight", 5, 82.5),
                   "Barbell_Bench_Press_-_Medium_Grip": ("hold_after_grind", 6, 60),
                   "Pullups": ("bodyweight_add_rep", 9, None)}
    assert "add weight on Back squat" in w["overview"]
    assert all(p["explanation"] for p in w["next_session"])


def test_end_workout_rejects_empty_or_foreign_sessions(client):
    a = client.post("/api/users", json={"name": "A"}).json()["id"]
    b = client.post("/api/users", json={"name": "B"}).json()["id"]
    sa = client.post("/api/sessions", json={"user_id": a}).json()["id"]
    assert client.post("/api/workouts/end", json={"user_id": a, "session_ids": [sa]}).status_code == 404
    client.post("/api/sets", json={"user_id": a, "session_id": sa, "exercise_id": "Barbell_Squat",
                                   "exercise_spoken": "squat", "sets": 1, "reps": 5, "weight": 100})
    # B cannot summarise A's session
    assert client.post("/api/workouts/end", json={"user_id": b, "session_ids": [sa]}).status_code == 404


def test_end_workout_saves_plan_to_account(client):
    uid = client.post("/api/users", json={"name": "Ana"}).json()["id"]
    sid = client.post("/api/sessions", json={"user_id": uid}).json()["id"]
    assert client.get(f"/api/users/{uid}/workouts/latest").status_code == 404

    def log(reps):
        client.post("/api/sets", json={"user_id": uid, "session_id": sid, "exercise_id": "Barbell_Squat",
                                       "exercise_spoken": "squat", "sets": 3, "reps": reps, "weight": 100})

    log(5)
    assert client.get(f"/api/users/{uid}/workouts").json() == []  # reviewing alone saves nothing
    client.post("/api/workouts/end", json={"user_id": uid, "session_ids": [sid]})
    assert client.get(f"/api/users/{uid}/workouts").json() == []

    saved = client.post("/api/workouts", json={"user_id": uid, "session_ids": [sid]}).json()
    assert saved["id"] and saved["saved_at"]
    assert [(p["exercise_id"], p["next_reps"]) for p in saved["next_session"]] == [("Barbell_Squat", 6)]

    latest = client.get(f"/api/users/{uid}/workouts/latest").json()
    assert latest["id"] == saved["id"] and latest["next_session"] == saved["next_session"]

    # Ending the same workout again (after one more set) updates the saved plan instead of adding a second one
    log(6)
    again = client.post("/api/workouts", json={"user_id": uid, "session_ids": [sid]}).json()
    assert again["id"] == saved["id"] and again["totals"]["sets"] == 6
    assert len(client.get(f"/api/users/{uid}/workouts").json()) == 1

    # Another lifter cannot save this workout or see the plan
    other = client.post("/api/users", json={"name": "Ben"}).json()["id"]
    assert client.post("/api/workouts", json={"user_id": other, "session_ids": [sid]}).status_code == 404
    assert client.get(f"/api/users/{other}/workouts").json() == []


def test_group_lifts_counts_reps_done_per_set():
    a, b = row("Barbell_Squat", 4, 5, 80), row("Barbell_Squat", 3, 5, 80)
    a.id, b.id = 1, 2
    (lf,) = workout.group_lifts([a, b], lambda i: "Back squat", {1: [5, 5, 3, 5]})
    assert lf.total_sets == 7
    assert lf.total_reps == 18 + 15
    assert lf.volume == 80 * 33
    assert lf.entries[0]["set_reps"] == [5, 5, 3, 5] and lf.entries[1]["set_reps"] is None


def test_overview_names_repeat_missed_in_words():
    assert "repeat_missed" not in workout.RULE_PHRASES["repeat_missed"]
