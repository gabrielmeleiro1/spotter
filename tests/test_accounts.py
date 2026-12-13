"""Simple accounts: optional PINs, login tokens, and keeping each PIN lifter's log private."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

from backend.app import auth, stt
from backend.app.db import database
from backend.app.db.models import AuthToken
from backend.app.llm import explainer
from backend.app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{(tmp_path / 'acc.db').as_posix()}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(stt, "available", lambda: False)
    monkeypatch.setattr(explainer, "available", lambda: False)
    monkeypatch.setattr(auth, "_failures", {})
    database.init_db()
    with TestClient(app) as c:
        yield c
    eng.dispose()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def a_set(user_id):
    return {"user_id": user_id, "exercise_id": "Barbell_Squat", "exercise_spoken": "squat", "sets": 3, "reps": 5,
            "weight": 100}


def test_pin_is_hashed_and_checked():
    stored = auth.hash_pin("1234")
    assert "1234" not in stored
    assert auth.verify_pin("1234", stored)
    assert not auth.verify_pin("4321", stored)
    assert auth.hash_pin("1234") != stored  # random salt
    assert not auth.verify_pin("1234", "garbage")


def test_lifter_without_pin_works_as_before(client):
    u = client.post("/api/users", json={"name": "Ben"}).json()
    assert u["has_pin"] is False and u["token"] is None
    assert client.post("/api/sets", json=a_set(u["id"])).status_code == 200
    assert len(client.get(f"/api/users/{u['id']}/sets").json()) == 1
    assert client.post("/api/users", json={"name": "Ben"}).json()["id"] == u["id"]  # same name: same lifter


def test_user_list_never_shows_the_hash(client):
    client.post("/api/users", json={"name": "Ana", "pin": "1234"})
    (row,) = client.get("/api/users").json()
    assert row["has_pin"] is True
    assert "pin_hash" not in row and row["token"] is None


def test_pin_format_is_validated(client):
    for bad in ["12", "123456789", "12ab"]:
        assert client.post("/api/users", json={"name": "X", "pin": bad}).status_code == 422


def test_pin_lifter_needs_a_token(client):
    u = client.post("/api/users", json={"name": "Ana", "pin": "1234"}).json()
    uid, h = u["id"], bearer(u["token"])
    for method, path in [("get", f"/api/users/{uid}/sets"), ("get", f"/api/users/{uid}/stats"),
                         ("get", f"/api/users/{uid}/plan"), ("get", f"/api/users/{uid}/plan/Barbell_Squat")]:
        assert getattr(client, method)(path).status_code == 401, path
        assert getattr(client, method)(path, headers=bearer("junk")).status_code == 401, path
        assert getattr(client, method)(path, headers=h).status_code != 401, path  # one plan is 404: no history yet
    assert client.post("/api/sessions", json={"user_id": uid}).status_code == 401
    assert client.post("/api/sets", json=a_set(uid)).status_code == 401
    saved = client.post("/api/sets", json=a_set(uid), headers=h).json()["set"]
    assert client.delete(f"/api/sets/{saved['id']}").status_code == 401
    assert client.delete(f"/api/sets/{saved['id']}", headers=h).status_code == 200


def test_one_lifters_token_does_not_open_another(client):
    a = client.post("/api/users", json={"name": "Ana", "pin": "1234"}).json()
    b = client.post("/api/users", json={"name": "Bea", "pin": "5678"}).json()
    assert client.get(f"/api/users/{b['id']}/sets", headers=bearer(a["token"])).status_code == 401


def test_name_with_pin_cannot_be_taken_over(client):
    client.post("/api/users", json={"name": "Ana", "pin": "1234"})
    assert client.post("/api/users", json={"name": "Ana"}).status_code == 409


def test_login(client):
    uid = client.post("/api/users", json={"name": "Ana", "pin": "1234"}).json()["id"]
    assert client.post(f"/api/users/{uid}/login", json={"pin": "0000"}).status_code == 401
    token = client.post(f"/api/users/{uid}/login", json={"pin": "1234"}).json()["token"]
    assert client.get(f"/api/users/{uid}/sets", headers=bearer(token)).status_code == 200


def test_lockout_after_wrong_pins(client):
    uid = client.post("/api/users", json={"name": "Ana", "pin": "1234"}).json()["id"]
    for _ in range(auth.MAX_TRIES):
        assert client.post(f"/api/users/{uid}/login", json={"pin": "0000"}).status_code == 401
    assert client.post(f"/api/users/{uid}/login", json={"pin": "1234"}).status_code == 429  # even the right one


def test_expired_token_is_refused(client):
    u = client.post("/api/users", json={"name": "Ana", "pin": "1234"}).json()
    with Session(database.engine) as s:
        t = s.get(AuthToken, u["token"])
        t.created_at = datetime.now(timezone.utc) - timedelta(days=auth.TOKEN_DAYS + 1)
        s.add(t)
        s.commit()
    assert client.get(f"/api/users/{u['id']}/sets", headers=bearer(u["token"])).status_code == 401


def test_change_and_remove_pin(client):
    u = client.post("/api/users", json={"name": "Ana"}).json()
    uid = u["id"]
    # set a PIN on an open lifter: no current PIN needed
    first = client.put(f"/api/users/{uid}/pin", json={"new_pin": "1234"}).json()
    assert first["has_pin"] and first["token"]
    # changing needs the current PIN, and logs out other devices
    assert client.put(f"/api/users/{uid}/pin", json={"current_pin": "9999", "new_pin": "5678"}).status_code == 401
    second = client.put(f"/api/users/{uid}/pin", json={"current_pin": "1234", "new_pin": "5678"}).json()
    assert client.get(f"/api/users/{uid}/sets", headers=bearer(first["token"])).status_code == 401
    assert client.get(f"/api/users/{uid}/sets", headers=bearer(second["token"])).status_code == 200
    # removing it opens the log again
    gone = client.put(f"/api/users/{uid}/pin", json={"current_pin": "5678", "new_pin": None}).json()
    assert gone["has_pin"] is False and gone["token"] is None
    assert client.get(f"/api/users/{uid}/sets").status_code == 200


def test_workouts_need_the_token(client):
    u = client.post("/api/users", json={"name": "Ana", "pin": "1234"}).json()
    uid, h = u["id"], bearer(u["token"])
    sid = client.post("/api/sessions", json={"user_id": uid, "mode": "manual"}, headers=h).json()["id"]
    client.post("/api/sets", json={**a_set(uid), "session_id": sid}, headers=h)
    body = {"user_id": uid, "session_ids": [sid]}
    for path in ["/api/workouts/end", "/api/workouts"]:
        assert client.post(path, json=body).status_code == 401, path
        assert client.post(path, json=body, headers=h).status_code == 200, path
    for path in [f"/api/users/{uid}/workouts", f"/api/users/{uid}/workouts/latest"]:
        assert client.get(path).status_code == 401, path
        assert client.get(path, headers=h).status_code == 200, path
