import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db import SessionLocal
from app.main import create_app
from app.models import AuditLog


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        yield c


def owner(client):
    r = client.post("/api/auth/setup", json={"username": "kunal", "name": "Kunal", "password": "secret1"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_four_separate_database_files(client, tmp_path):
    with SessionLocal() as s:
        names = {row[1]: row[2] for row in s.execute(text("PRAGMA database_list"))}
    for name, file in (("main", "global.db"), ("canteen", "canteen.db"), ("gat1", "gat1.db"), ("gat2", "gat2.db")):
        assert names[name].endswith(file)
        assert (tmp_path / file).exists()


def test_first_run_setup_then_login(client):
    assert client.get("/api/auth/status").json() == {"needs_setup": True, "needs_code": False}
    owner(client)
    assert client.get("/api/auth/status").json()["needs_setup"] is False
    # setup cannot be run twice
    assert client.post("/api/auth/setup", json={"username": "other", "name": "X", "password": "secret1"}).status_code == 409

    assert client.post("/api/auth/login", json={"username": "kunal", "password": "wrong"}).status_code == 401
    r = client.post("/api/auth/login", json={"username": "kunal", "password": "secret1"})
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/auth/me", headers=headers).json()["role"] == "owner"

    client.post("/api/auth/logout", headers=headers)
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_roles_and_companies(client):
    h = owner(client)
    r = client.post("/api/users", headers=h, json={"username": "vinay", "name": "Vinay", "password": "secret2", "role": "staff"})
    assert r.status_code == 200, r.text
    assert client.post("/api/users", headers=h, json={"username": "vinay", "name": "V", "password": "secret2", "role": "staff"}).status_code == 409

    staff = client.post("/api/auth/login", json={"username": "vinay", "password": "secret2"}).json()["token"]
    sh = {"Authorization": f"Bearer {staff}"}
    assert client.get("/api/users", headers=sh).status_code == 403  # staff cannot manage users
    assert [c["name"] for c in client.get("/api/companies", headers=sh).json()] == ["Raghav Enterprises", "Rama Enterprises"]
    assert client.get("/api/companies").status_code == 401


def test_audit_log_records_who_and_hides_passwords(client):
    h = owner(client)
    me = client.get("/api/auth/me", headers=h).json()
    client.post("/api/users", headers=h, json={"username": "rahul", "name": "Rahul", "password": "secret3", "role": "accounts"})
    with SessionLocal() as s:
        row = s.scalar(select(AuditLog).where(AuditLog.new.contains('"rahul"')))
    assert row.action == "create" and row.table_name == "users"
    assert row.user_id == me["id"]
    assert json.loads(row.new)["password_hash"] == "***"
