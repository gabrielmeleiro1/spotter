"""Custom lifts: CRUD API, matcher + regex integration, and progression planning."""
import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, create_engine

from backend.app import stt
from backend.app.db import database
from backend.app.exercises import matcher
from backend.app.llm import rules_parser
from backend.app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_spotter.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(stt, "available", lambda: False)
    database.init_db()
    matcher.invalidate_cache()
    with TestClient(app) as c:
        yield c
    matcher.invalidate_cache()
    eng.dispose()


def test_create_match_log_edit_delete_custom_lift(client):
    base_count = len(client.get("/api/exercises").json())
    assert base_count == 14

    # Create a custom weighted lift with spoken aliases
    r = client.post("/api/exercises", json={
        "name": "Bulgarian split squat",
        "aliases": ["split squat", "bss"],
        "equipment": "dumbbell",
        "primary_muscles": ["legs"],
    })
    assert r.status_code == 200
    created = r.json()
    ex_id = created["id"]
    assert ex_id == "Custom_Bulgarian_Split_Squat"
    assert created["custom"] is True
    assert created["bodyweight"] is False
    assert created["aliases"] == ["split squat", "bss"]

    # Matcher and regex parser recognize it immediately (name and alias)
    assert matcher.match("split squat")[0] == ex_id
    assert matcher.match("BSS")[0] == ex_id
    parsed = rules_parser.parse("bss, three sets of eight at twenty kilos")
    assert matcher.match(parsed.exercise)[0] == ex_id
    assert (parsed.sets, parsed.reps, parsed.weight) == (3, 8, 20.0)

    # Duplicate name is rejected (case-insensitive)
    dup = client.post("/api/exercises", json={"name": "bulgarian split squat"})
    assert dup.status_code == 409

    # Built-in lifts cannot be edited or deleted
    assert client.patch("/api/exercises/Barbell_Squat", json={"name": "My squat"}).status_code == 400
    assert client.delete("/api/exercises/Barbell_Squat").status_code == 400

    # Logging a set and generating a next-session plan works end-to-end
    user = client.post("/api/users", json={"name": "Alex", "unit": "kg"}).json()
    saved = client.post("/api/sets", json={
        "user_id": user["id"],
        "mode": "manual",
        "exercise_id": ex_id,
        "exercise_spoken": "Bulgarian split squat",
        "sets": 3,
        "reps": 8,
        "weight": 20,
        "unit": "kg",
        "rpe": 8,
    })
    assert saved.status_code == 200
    plan = saved.json()["plan"]
    assert plan["exercise_id"] == ex_id
    assert plan["exercise_name"] == "Bulgarian split squat"
    assert (plan["rule"], plan["next_weight"], plan["next_reps"]) == ("add_weight", 22.5, 5)

    # Edit custom lift: switch to bodyweight & update aliases
    edited = client.patch(f"/api/exercises/{ex_id}", json={
        "name": "Rear-foot elevated split squat",
        "aliases": ["rfess"],
        "equipment": "body only",
        "primary_muscles": ["glutes"],
    })
    assert edited.status_code == 200
    assert edited.json()["bodyweight"] is True
    assert matcher.match("rfess")[0] == ex_id
    assert matcher.name_of(ex_id) == "Rear-foot elevated split squat"

    # Delete custom lift: removed from catalog, logged set history preserved safely
    deleted = client.delete(f"/api/exercises/{ex_id}")
    assert deleted.status_code == 200
    assert len(client.get("/api/exercises").json()) == base_count
    sets = client.get(f"/api/users/{user['id']}/sets").json()
    assert len(sets) == 1
    assert sets[0]["exercise_id"] is None
    assert sets[0]["exercise_spoken"] == "Bulgarian split squat"


def test_custom_alias_never_shadows_core_lift(client):
    r = client.post("/api/exercises", json={
        "name": "Goblet squat",
        "aliases": ["squat", "goblet"],
        "equipment": "kettlebell",
    })
    assert r.status_code == 200
    assert matcher.match("squat")[0] == "Barbell_Squat"
    assert matcher.match("goblet")[0] == r.json()["id"]
