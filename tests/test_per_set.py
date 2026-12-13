"""Per-set reps: the repeat_missed rule, and storing set_reps through the API."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlmodel import create_engine

from backend.app import stt
from backend.app.db import database
from backend.app.exercises import matcher
from backend.app.llm import explainer
from backend.app.main import app
from backend.app.planner.rules import next_session
from backend.app.schemas import SetEntry, SetIn


def e(**kw):
    return SetEntry(**{"exercise": "squat", "sets": 4, "reps": 5, "weight": 100, **kw})


def test_short_set_repeats_the_session():
    p = next_session("Barbell_Squat", [e()], [5, 5, 5, 4])
    assert (p.rule, p.next_sets, p.next_reps, p.next_weight) == ("repeat_missed", 4, 5, 100)
    assert p.last["set_reps"] == [5, 5, 5, 4]


def test_short_set_beats_add_weight():
    # 4x8 is the top of the range, but one set only got 7: do not add weight yet
    p = next_session("Barbell_Squat", [e(reps=8, rpe=8)], [8, 8, 8, 7])
    assert (p.rule, p.next_weight, p.next_reps) == ("repeat_missed", 100, 8)


def test_two_grinds_still_deload_first():
    p = next_session("Barbell_Squat", [e(rpe=10), e(rpe=9.5)], [5, 5, 4, 3])
    assert p.rule == "deload"


def test_no_set_reps_keeps_old_behaviour():
    assert next_session("Barbell_Squat", [e(reps=6)]).rule == "add_rep"


def test_set_in_validates_set_reps():
    base = dict(user_id=1, exercise_spoken="squat", sets=3, reps=5)
    assert SetIn(**base, set_reps=[5, 5, 5]).set_reps is None  # all on target: nothing extra to store
    assert SetIn(**base, set_reps=[5, 5, 3]).set_reps == [5, 5, 3]
    with pytest.raises(ValidationError):
        SetIn(**base, set_reps=[5, 5])
    with pytest.raises(ValidationError):
        SetIn(**base, set_reps=[5, 5, 101])


@pytest.fixture
def client(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{(tmp_path / 'p.db').as_posix()}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(stt, "available", lambda: False)
    monkeypatch.setattr(explainer, "available", lambda: False)
    database.init_db()
    matcher.invalidate_cache()
    with TestClient(app) as c:
        yield c
    matcher.invalidate_cache()
    eng.dispose()


def test_api_stores_set_reps_and_plans_from_them(client):
    uid = client.post("/api/users", json={"name": "Ana"}).json()["id"]
    body = {"user_id": uid, "exercise_id": "Barbell_Squat", "exercise_spoken": "squat", "sets": 4, "reps": 5,
            "weight": 100}

    r = client.post("/api/sets", json={**body, "set_reps": [5, 5, 5, 4]}).json()
    assert r["set"]["set_reps"] == [5, 5, 5, 4]
    assert (r["plan"]["rule"], r["plan"]["next_weight"]) == ("repeat_missed", 100)
    assert "5, 5, 5, 4" in r["plan"]["explanation"]

    # Next time every set is complete: back to normal progression
    r2 = client.post("/api/sets", json={**body, "set_reps": [5, 5, 5, 5]}).json()
    assert r2["set"]["set_reps"] is None and r2["plan"]["rule"] == "add_rep"

    assert [s["set_reps"] for s in client.get(f"/api/users/{uid}/sets").json()] == [None, [5, 5, 5, 4]]
    assert client.post("/api/sets", json={**body, "set_reps": [5]}).status_code == 422

    client.delete(f"/api/sets/{r2['set']['id']}")
    client.delete(f"/api/sets/{r['set']['id']}")
    assert client.get(f"/api/users/{uid}/sets").json() == []
