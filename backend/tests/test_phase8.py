import io
import zipfile

from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app import auth
from app.backup import ITEMS, copy_all
from app.db import SessionLocal, create_tables, make_engine
from app.main import create_app
from test_phase1 import api, ok  # noqa: F401  (pytest fixture)
from test_phase2 import add_dc, setup_masters


def test_a_newer_version_adds_its_columns_and_keeps_the_data(api):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item, remark="kept"))
    engine = SessionLocal.kw["bind"]
    with engine.begin() as c:  # the tables as an older version of the app made them
        c.execute(text("ALTER TABLE items DROP COLUMN hsn"))
        c.execute(text("ALTER TABLE canteen.challans DROP COLUMN order_no"))
        c.execute(text("ALTER TABLE canteen.challan_lines DROP COLUMN category"))
    create_tables(engine)  # what the next start does
    with engine.connect() as c:
        assert "hsn" in {col["name"] for col in inspect(c).get_columns("items")}
        assert "order_no" in {col["name"] for col in inspect(c).get_columns("challans", schema="canteen")}
    got = ok(api.get(f"/api/ws/canteen/challans/{dc['id']}"))
    assert got["remark"] == "kept" and got["order_no"] is None and ok(api.get("/api/items"))[0]["name"] == "BISCUIT"
    assert [l["category"] for l in got["lines"]] == ["dry"]  # older lines take their DC's type


def test_a_backup_holds_everything_and_restores(api, tmp_path):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item))
    photo = ok(api.post("/api/attachments", files={"file": ("bill.pdf", b"%PDF-1.4 test")}))["name"]
    ok(api.post("/api/users", json={"username": "vinay", "name": "Vinay", "password": "secret2", "role": "staff"}))
    staff = ok(api.post("/api/auth/login", json={"username": "vinay", "password": "secret2"}))["token"]
    assert api.get("/api/backup", headers={"Authorization": f"Bearer {staff}"}).status_code == 403  # owner only

    r = api.get("/api/backup")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    zipfile.ZipFile(io.BytesIO(r.content)).extractall(tmp_path / "unzipped")
    backup, restored = make_engine(tmp_path / "unzipped"), make_engine(tmp_path / "restored")
    counts = copy_all(backup, restored)  # restoring = copying the backup into an empty database
    assert counts["canteen.challans"] == 1 and counts["attachments"] == 1 and counts["users"] == 2
    try:
        copy_all(backup, restored)
        raise AssertionError("copied twice")
    except ValueError as e:
        assert "already has data" in str(e)
    backup.dispose()
    restored.dispose()

    with TestClient(create_app(tmp_path / "restored")) as c:  # the restored copy works, logins included
        c.headers["Authorization"] = "Bearer " + ok(c.post("/api/auth/login", json={"username": "kunal", "password": "secret1"}))["token"]
        assert [d["number"] for d in ok(c.get("/api/ws/canteen/challans"))] == [dc["number"]]
        assert c.get(f"/api/attachments/{photo}").content == b"%PDF-1.4 test"


def test_only_the_items_and_their_prices_go_to_a_live_database(api, tmp_path):
    jails, item = setup_masters(api)  # BISCUIT, Rs 100
    vendor = ok(api.post("/api/parties", json={"name": "Balaji Food Traders", "type": "vendor"}))
    ok(api.post("/api/items", json={"name": "TOOR DAL", "category": "dry", "unit": "KG", "gst_rate": 5, "hsn": "0713",
                                    "default_vendor_id": vendor["id"], "rate": 150, "rate_from": "2026-04-01"}))
    ok(api.post(f"/api/items/{item['id']}/rates", json={"effective_from": "2026-10-01", "rate": 110}))
    ok(add_dc(api, jails, item))
    live = make_engine(tmp_path / "live")
    counts = copy_all(SessionLocal.kw["bind"], live, ITEMS)
    assert {k: n for k, n in counts.items() if n} == {"items": 2, "item_rates": 3}
    with live.connect() as c:
        assert c.execute(text("select count(*) from parties")).scalar() == 0
        assert c.execute(text("select count(*) from canteen.challans")).scalar() == 0
        toor = c.execute(text("select hsn, gst_rate, unit, default_vendor_id from items where name = 'TOOR DAL'")).one()
        assert (toor[0], float(toor[1]), toor[2], toor[3]) == ("0713", 5, "KG", None)
    try:
        copy_all(SessionLocal.kw["bind"], live, ITEMS)
        raise AssertionError("copied twice")
    except ValueError as e:
        assert "items already has data" in str(e)
    live.dispose()


def test_online_only_the_setup_code_makes_the_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "SETUP_CODE", "from-render")
    owner = {"username": "kunal", "name": "Kunal", "password": "secret1"}
    with TestClient(create_app(tmp_path)) as c:
        assert ok(c.get("/api/auth/status")) == {"needs_setup": True, "needs_code": True}
        assert c.post("/api/auth/setup", json=owner).status_code == 403
        assert c.post("/api/auth/setup", json=owner, headers={"X-Setup-Code": "guess"}).status_code == 403
        ok(c.post("/api/auth/setup", json=owner, headers={"X-Setup-Code": "from-render"}))
        assert ok(c.get("/api/auth/status"))["needs_setup"] is False


def test_five_wrong_passwords_lock_the_username_for_a_while(api, monkeypatch):
    monkeypatch.setattr(auth, "FAILED", {})
    for _ in range(5):
        assert api.post("/api/auth/login", json={"username": "kunal", "password": "nope"}).status_code == 401
    r = api.post("/api/auth/login", json={"username": "kunal", "password": "secret1"})
    assert r.status_code == 429 and "15 minutes" in r.json()["detail"]
    assert api.get("/api/auth/me").status_code == 200  # someone already logged in stays logged in
    api.post("/api/auth/login", json={"username": "nobody", "password": "x"})
    assert "nobody" not in auth.FAILED  # only real usernames are counted


def test_the_owner_resets_a_password_and_switches_a_user_off(api):
    vinay = ok(api.post("/api/users", json={"username": "vinay", "name": "Vinay", "password": "secret2", "role": "staff"}))
    old = {"Authorization": "Bearer " + ok(api.post("/api/auth/login", json={"username": "vinay", "password": "secret2"}))["token"]}
    edit = {"name": "Vinay K", "role": "accounts", "active": True, "password": "newpass9"}
    assert api.put(f"/api/users/{vinay['id']}", json=edit, headers=old).status_code == 403  # only the owner
    assert ok(api.put(f"/api/users/{vinay['id']}", json=edit))["role"] == "accounts"
    assert api.get("/api/auth/me", headers=old).status_code == 401  # a new password logs them out everywhere
    assert api.post("/api/auth/login", json={"username": "vinay", "password": "secret2"}).status_code == 401
    ok(api.post("/api/auth/login", json={"username": "vinay", "password": "newpass9"}))
    ok(api.put(f"/api/users/{vinay['id']}", json={**edit, "password": None, "active": False}))
    assert api.post("/api/auth/login", json={"username": "vinay", "password": "newpass9"}).status_code == 401
    me = ok(api.get("/api/auth/me"))
    assert api.put(f"/api/users/{me['id']}", json={"name": "K", "role": "staff", "active": True}).status_code == 400
