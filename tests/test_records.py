"""Personal records: e1RM, best per lift, new records on save, and the API."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import create_engine

from backend.app import stt
from backend.app.db import database
from backend.app.db.models import LoggedSet
from backend.app.llm import explainer
from backend.app.main import app
from backend.app.planner import records

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def row(weight, reps, days=0, sets=3):
    return LoggedSet(user_id=1, exercise_id="Barbell_Squat", exercise_spoken="squat", sets=sets, reps=reps,
                     weight=weight, created_at=T0 + timedelta(days=days))


def test_e1rm():
    assert records.e1rm(100, 1) == 100
    assert records.e1rm(100, 5) == 116.5  # 116.67 rounded to 0.5
    assert records.e1rm(80, 10) == 106.5
    assert records.e1rm(None, 5) is None  # bodyweight
    assert records.e1rm(50, 15) is None  # too many reps to estimate


def test_best_picks_top_e1rm_and_heaviest():
    b = records.best([row(100, 5), row(110, 1, days=2), row(105, 3, days=4)])
    assert b["heaviest"]["weight"] == 110
    assert b["e1rm"]["value"] == 116.5 and b["e1rm"]["weight"] == 100  # 100x5 beats 110x1 (110) and 105x3 (115.5)
    assert records.best([row(None, 8)]) is None


def test_new_records():
    earlier = [row(100, 5), row(100, 5, days=3)]
    assert records.new_records([], row(100, 5)) == []  # first time: nothing to beat
    assert records.new_records(earlier, row(100, 5, days=5)) == []
    found = {r["kind"]: r for r in records.new_records(earlier, row(102.5, 5, days=5))}
    assert found["weight"]["value"] == 102.5 and found["weight"]["previous"] == 100
    assert found["e1rm"]["value"] == 119.5 and found["e1rm"]["previous"] == 116.5
    only_e1rm = records.new_records(earlier, row(95, 8, days=5))  # 95x8 = 120.5 e1RM, lighter than 100
    assert [r["kind"] for r in only_e1rm] == ["e1rm"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{(tmp_path / 'r.db').as_posix()}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(stt, "available", lambda: False)
    monkeypatch.setattr(explainer, "available", lambda: False)
    database.init_db()
    with TestClient(app) as c:
        yield c
    eng.dispose()


def test_api_reports_records(client):
    uid = client.post("/api/users", json={"name": "Ana"}).json()["id"]
    squat = {"user_id": uid, "exercise_id": "Barbell_Squat", "exercise_spoken": "squat", "sets": 3, "reps": 5}
    assert client.post("/api/sets", json={**squat, "weight": 100}).json()["records"] == []
    assert client.post("/api/sets", json={**squat, "weight": 100}).json()["records"] == []
    kinds = {r["kind"] for r in client.post("/api/sets", json={**squat, "weight": 105}).json()["records"]}
    assert kinds == {"e1rm", "weight"}
    rec = client.get(f"/api/users/{uid}/stats").json()["records"]["Barbell_Squat"]
    assert rec["heaviest"]["weight"] == 105 and rec["e1rm"]["value"] == 122.5
