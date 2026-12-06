import io
import os
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.db import WORKSPACES, SessionLocal, make_engine
from app.main import create_app
from app.models import AuditLog

REAL_SHEET = Path(__file__).resolve().parents[3] / "refrece" / "NOV-2026.xlsx"


# Set TEST_DATABASE_URL to a throwaway Postgres (never Supabase) to run every test there too; it is wiped per test.
PG = os.environ.get("TEST_DATABASE_URL")
assert not PG or make_url(PG).host in ("localhost", "127.0.0.1"), "TEST_DATABASE_URL must be a throwaway local database"


@pytest.fixture
def api(tmp_path):
    if PG:
        engine = make_engine(tmp_path, PG)
        with engine.begin() as c:
            for schema in ("public", *WORKSPACES):
                c.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
            c.execute(text("CREATE SCHEMA public"))
        engine.dispose()
    with TestClient(create_app(tmp_path, url=PG)) as c:
        r = c.post("/api/auth/setup", json={"username": "kunal", "name": "Kunal", "password": "secret1"})
        c.headers["Authorization"] = f"Bearer {r.json()['token']}"
        yield c


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def rate_sheet(rows) -> bytes:
    """A workbook laid out like the NCCF RATE SHEET 26-28 tab."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "RATE SHEET 26-28"
    ws.append(["NATIONAL COOPERATIVE CONSUMERS FEDERATION OF INDIA Ltd."])
    ws.append([])
    ws.append(["Sr. No.", "Description of Work / Items", "HSN CODE", "GST %", "Qty", "Units", "Rate", "VENDOR"])
    for n, r in enumerate(rows, 1):
        ws.append([n, *r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(api, content: bytes, day: str):
    return api.post("/api/items/import-rate-sheet", data={"effective_from": day},
                    files={"file": ("rates.xlsx", content)})


def test_masters_need_login(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        assert c.get("/api/items").status_code == 401


def test_known_jails_and_billing_parties_are_there(api):
    projects = {p["code"]: p for p in ok(api.get("/api/projects"))}
    assert projects["YCJ"]["workspaces"] == ["canteen", "gat1", "gat2"]
    assert projects["YOJ"]["workspaces"] == ["canteen", "gat1"]
    parties = {p["name"]: p["type"] for p in ok(api.get("/api/parties"))}
    assert parties == {"NCCF": "billing", "M.P. Bhutada": "billing"}


def test_party_add_edit_remove(api):
    p = ok(api.post("/api/parties", json={"name": " Shivleela Foods ", "type": "vendor", "gstin": "27abcde1234f1z5",
                                          "email": "", "opening_balance": "-1500.50"}))
    assert (p["name"], p["gstin"], p["email"], p["opening_balance"]) == ("Shivleela Foods", "27ABCDE1234F1Z5", None, -1500.5)
    # same name in other case is a duplicate; a bad GSTIN or email is refused
    assert api.post("/api/parties", json={"name": "SHIVLEELA FOODS", "type": "vendor"}).status_code == 409
    assert api.post("/api/parties", json={"name": "X", "type": "vendor", "gstin": "123"}).status_code == 422
    assert api.post("/api/parties", json={"name": "X", "type": "vendor", "email": "nope"}).status_code == 422

    p = ok(api.put(f"/api/parties/{p['id']}", json={"name": "Shivleela Foods", "type": "vendor", "credit_days": 15}))
    assert p["credit_days"] == 15 and p["gstin"] is None
    ok(api.delete(f"/api/parties/{p['id']}"))
    assert api.put(f"/api/parties/{p['id']}", json={"name": "Y", "type": "vendor"}).status_code == 404


def test_project_codes_are_unique(api):
    p = ok(api.post("/api/projects", json={"name": "Nashik Road Jail", "code": "nrj", "workspaces": ["canteen"]}))
    assert p["code"] == "NRJ"
    assert api.post("/api/projects", json={"name": "Other", "code": "NRJ", "workspaces": ["gat1"]}).status_code == 409
    assert api.post("/api/projects", json={"name": "Other", "code": "OTH", "workspaces": []}).status_code == 422


def test_item_rates_are_dated(api):
    body = {"name": "nc  besan 1kg", "hsn": "11061000", "gst_rate": 0, "unit": "kg", "category": "dry",
            "rate": 137, "rate_from": "2026-04-01"}
    item = ok(api.post("/api/items", json=body))
    assert (item["name"], item["unit"], item["rate"], item["rate_from"]) == ("NC BESAN 1KG", "KG", 137, "2026-04-01")

    # Editing other fields with the same rate adds no rate row; a new rate from a date adds one.
    ok(api.put(f"/api/items/{item['id']}", json={**body, "weight": "1 KG"}))
    assert len(ok(api.get(f"/api/items/{item['id']}/rates"))) == 1
    ok(api.put(f"/api/items/{item['id']}", json={**body, "rate": 140, "mrp": 150, "rate_from": "2026-11-01"}))
    rates = ok(api.get(f"/api/items/{item['id']}/rates"))
    assert [(r["effective_from"], r["rate"], r["mrp"]) for r in rates] == [
        ("2026-11-01", 140, 150), ("2026-04-01", 137, None)]
    assert ok(api.get("/api/items"))[0]["rate"] == 140

    # A future rate does not change today's rate; the same start date corrects in place.
    ok(api.post(f"/api/items/{item['id']}/rates", json={"effective_from": "2099-01-01", "rate": 999}))
    ok(api.post(f"/api/items/{item['id']}/rates", json={"effective_from": "2099-01-01", "rate": 990}))
    assert ok(api.get("/api/items"))[0]["rate"] == 140
    assert [r["rate"] for r in ok(api.get(f"/api/items/{item['id']}/rates"))] == [990, 140, 137]

    assert api.post("/api/items", json={**body, "name": "NC Besan 1KG"}).status_code == 409


def test_rate_sheet_import(api):
    sheet = rate_sheet([
        ["NC SWEET CORN 1KG", 7099900, 0, 1, "KG", 180, None],                 # leading zero lost by Excel
        ["NC РОНА СHIWDA 1KG CHITALE", "21069099", 0.05, 1, "KG", 368, None],  # Cyrillic look-alikes
        ["NC TOOTHPASTE 40GM", 33061020, 0.05, 1, "Nos", 19.9, "Balaji Food Traders"],
        ["NC NO RATE ITEM", 1234, 0.05, 1, "Nos", None, None],
    ])
    res = ok(upload(api, sheet, "2026-04-01"))
    assert (res["rows"], res["added"], res["rates"], res["skipped"]) == (3, 3, 3, ["NC NO RATE ITEM: no rate"])
    items = {i["name"]: i for i in ok(api.get("/api/items"))}
    corn, poha, paste = items["NC SWEET CORN 1KG"], items["NC POHA CHIWDA 1KG CHITALE"], items["NC TOOTHPASTE 40GM"]
    assert (corn["hsn"], corn["category"], corn["gst_rate"]) == ("07099900", "wet", 0)
    assert (poha["category"], poha["gst_rate"], poha["rate"]) == ("dry", 5, 368)
    assert (paste["rate"], paste["unit"], paste["default_vendor"]) == (19.9, "NOS", "Balaji Food Traders")

    # Same sheet again changes nothing; a new rate from a later date adds only that rate.
    res = ok(upload(api, sheet, "2026-04-01"))
    assert (res["added"], res["updated"], res["rates"]) == (0, 0, 0)
    sheet2 = rate_sheet([["NC SWEET CORN 1KG", "07099900", 0, 1, "KG", 190, None]])
    assert ok(upload(api, sheet2, "2027-04-01"))["rates"] == 1
    assert [r["rate"] for r in ok(api.get(f"/api/items/{corn['id']}/rates"))] == [190, 180]

    assert upload(api, b"not a spreadsheet", "2026-04-01").status_code == 400


@pytest.mark.skipif(not REAL_SHEET.exists(), reason="the NOV-2026 workbook is not here")
def test_real_rate_sheet_imports_all_392_items(api):
    res = ok(upload(api, REAL_SHEET.read_bytes(), "2026-04-01"))
    assert (res["rows"], res["added"], res["skipped"]) == (392, 392, [])
    items = ok(api.get("/api/items"))
    assert all(i["name"].isascii() and len(i["hsn"]) == 8 and i["rate"] > 0 for i in items)
    assert {i["gst_rate"] for i in items} == {0, 5, 18, 40}


def test_vendor_item_names(api):
    vendor = ok(api.post("/api/parties", json={"name": "Shivleela Foods", "type": "vendor"}))
    item = ok(api.post("/api/items", json={"name": "NC SHENGDANE CHIKKI 40 GM", "category": "dry", "rate": 10}))
    m = ok(api.post(f"/api/parties/{vendor['id']}/item-names", json={"vendor_name": "Chikki 40g", "item_id": item["id"]}))
    assert m["item_name"] == "NC SHENGDANE CHIKKI 40 GM"
    assert api.post(f"/api/parties/{vendor['id']}/item-names",
                    json={"vendor_name": "CHIKKI 40G", "item_id": item["id"]}).status_code == 409
    nccf = next(p for p in ok(api.get("/api/parties")) if p["name"] == "NCCF")
    assert api.post(f"/api/parties/{nccf['id']}/item-names",
                    json={"vendor_name": "x", "item_id": item["id"]}).status_code == 400

    # Removing the item removes its mapping and rates, and the log keeps both.
    ok(api.delete(f"/api/items/{item['id']}"))
    assert ok(api.get(f"/api/parties/{vendor['id']}/item-names")) == []
    with SessionLocal() as s:
        gone = set(s.scalars(select(AuditLog.table_name).where(AuditLog.action == "delete")))
    assert gone == {"items", "item_rates", "vendor_item_names"}


def test_exports_are_excel(api):
    ok(api.post("/api/items", json={"name": "NC POHA 1KG", "category": "dry", "rate": 76}))
    for path, first in (("items-export", "NC POHA 1KG"), ("parties-export", "M.P. Bhutada"), ("projects-export", "Yerwada Central Jail")):
        r = api.get(f"/api/{path}")
        assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"]
        ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
        assert ws.cell(2, 1).value == first
