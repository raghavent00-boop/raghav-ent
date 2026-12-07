from sqlalchemy import select

from app.db import SessionLocal
from app.models import AuditLog
import pytest

from test_phase1 import api, ok, rate_sheet, upload  # noqa: F401  (fixture)
from test_phase2 import WORKBOOKS
from test_phase5 import groq


def item(api, name, category, **kw):
    return ok(api.post("/api/items", json={"name": name, "category": category, "rate_from": "2026-04-01", **kw}))


def names(api, ws):
    return [i["name"] for i in ok(api.get(f"/api/items?ws={ws}"))]


def test_items_are_kept_per_workspace(api):
    biscuit, fish = item(api, "Biscuit", "dry", rate=10), item(api, "Fish", "wet", rate=200)
    rice, onion = item(api, "Rice", "ration", rate=40), item(api, "Onion", "vegetable", rate=30)
    assert names(api, "canteen") == ["BISCUIT", "FISH"]
    assert names(api, "gat1") == ["RICE"] and names(api, "gat2") == ["ONION"]
    assert len(ok(api.get("/api/items"))) == 4  # no workspace: all of them (vendor name mapping)
    assert api.get("/api/items?ws=overall").status_code == 422

    r = api.post("/api/items", json={"name": "rice", "category": "dry"})  # one name, one item, in one workspace
    assert r.status_code == 409 and "Gat 1" in r.json()["detail"]
    r = api.put(f"/api/items/{fish['id']}", json={"name": "Biscuit", "category": "wet"})
    assert r.status_code == 409 and "Canteen" in r.json()["detail"]

    jails = {p["code"]: p["id"] for p in ok(api.get("/api/projects"))}
    vendor = ok(api.post("/api/parties", json={"name": "Balaji", "type": "vendor"}))
    dc = {"date": "2026-11-20", "project_id": jails["YCJ"], "lines": [{"item_id": rice["id"], "delivered": 1}]}
    r = api.post("/api/ws/canteen/challans", json=dc)
    assert r.status_code == 400 and r.json()["detail"] == "Line 1: RICE is a Gat 1 item, not one of this workspace's"
    ok(api.post("/api/ws/gat1/challans", json=dc))
    order = {"number": "7", "order_date": "2026-11-20", "project_id": jails["YCJ"], "category": "vegetable",
             "lines": [{"item_id": onion["id"], "qty": 1}, {"item_id": biscuit["id"], "qty": 1}]}
    r = api.post("/api/ws/gat2/demand-orders", json=order)
    assert r.status_code == 400 and "Line 2: BISCUIT is a Canteen item" in r.json()["detail"]
    line = {"item_id": onion["id"], "qty": 1, "rate": 30}
    bill = {"party_id": vendor["id"], "bill_no": "1", "date": "2026-11-20", "lines": [{**line, "vendor_item": "Onion"}]}
    assert "Gat 2 item" in api.post("/api/ws/gat1/purchase-bills", json=bill).json()["detail"]
    ok(api.post("/api/ws/gat2/purchase-bills", json=bill))
    doc = {"party_id": vendor["id"], "date": "2026-11-20", "lines": [line]}
    assert api.post("/api/ws/canteen/purchase-docs/order", json=doc).status_code == 400
    sale = {"number": "S1", "date": "2026-11-20", "lines": [line]}
    assert api.post("/api/ws/canteen/sale-invoices", json=sale).status_code == 400
    ok(api.post("/api/ws/gat2/sale-invoices", json=sale))
    # a vendor's name learnt for an item of another workspace does not match it here
    bill2 = {**bill, "bill_no": "2", "lines": [{"vendor_item": "Onion", "qty": 1, "rate": 30}]}
    assert ok(api.post("/api/ws/gat1/purchase-bills", json=bill2))["lines"][0]["item_id"] is None


def test_ai_reads_do_not_offer_another_workspaces_item(api, monkeypatch):
    onion = item(api, "Onion", "vegetable", rate=30)
    jails = {p["code"]: p["id"] for p in ok(api.get("/api/projects"))}
    vendor = ok(api.post("/api/parties", json={"name": "Balaji", "type": "vendor"}))
    ok(api.post("/api/ws/gat2/purchase-bills", json={"party_id": vendor["id"], "bill_no": "1", "date": "2026-11-20",
                                                     "lines": [{"vendor_item": "Onion", "item_id": onion["id"],
                                                                "qty": 1, "rate": 30}]}))
    ok(api.post("/api/ws/gat2/demand-orders", json={
        "number": "7", "order_date": "2026-11-20", "project_id": jails["YCJ"], "category": "vegetable",
        "lines": [{"item_id": onion["id"], "qty": 1, "written": "kanda"}]}))
    ok(api.put("/api/settings", json={"groq_api_key": "gsk_not_a_real_key"}))
    groq(monkeypatch, {"vendor": "Balaji", "bill_no": "2", "lines": [{"name": "Onion", "qty": 1, "rate": 30}]},
         {"order_no": "8", "lines": [{"written": "kanda", "qty": 1}]})
    line = ok(api.post("/api/ws/gat1/purchase-bills/read", json={"text": "Onion 1 x 30"}))["lines"][0]
    assert (line["item_id"], line["sure"]) == (None, False)  # learnt in Gat 2: not offered in Gat 1
    line = ok(api.post("/api/ws/gat1/demand-orders/read", json={"text": "kanda 1"}))["lines"][0]
    assert (line["item_id"], line["sure"]) == (None, False)


@pytest.mark.skipif(not (WORKBOOKS / "NOV-2026.xlsx").exists(), reason="reference workbooks not here")
def test_old_workbook_lines_stay_in_their_workspace(api):
    chawli = item(api, "Chawli", "vegetable", rate=40)  # NOV's YCJ RATION sheet has a CHAWLI row too
    nov = ok(api.post("/api/import/challan-workbook",
                      files={"file": ("NOV-2026.xlsx", (WORKBOOKS / "NOV-2026.xlsx").read_bytes())}))
    assert any("CHAWLI is a Gat 2 item" in n for s in nov["sheets"] if s["workspace"] == "gat1" for n in s["notes"])
    for c in ok(api.get("/api/ws/gat1/challans")):
        lines = ok(api.get(f"/api/ws/gat1/challans/{c['id']}"))["lines"]
        assert chawli["id"] not in {ln["item_id"] for ln in lines}
    assert flag(api, chawli["id"]) is None  # the ration sheet's rate is not put on the vegetable


def flag(api, id):
    i = next(i for i in ok(api.get("/api/items")) if i["id"] == id)
    return i["rate_changed_at"] and (i["rate_was"], i["rate_new"], i["rate_changed_from"])


def test_tender_rate_changes_are_flagged(api):
    toor = item(api, "Toor dal", "dry", rate=100)
    rates = f"/api/items/{toor['id']}/rates"
    assert flag(api, toor["id"]) is None  # the first rate is not a change
    ok(api.post(rates, json={"effective_from": "2026-05-01", "rate": 100, "mrp": 120}))
    assert flag(api, toor["id"]) is None  # only the MRP changed
    assert ok(api.get("/api/items-rate-changed?ws=canteen"))["count"] == 0

    ok(api.post(rates, json={"effective_from": "2026-06-01", "rate": 110}))
    assert flag(api, toor["id"]) == (100, 110, "2026-06-01")
    assert ok(api.get("/api/items-rate-changed?ws=canteen"))["count"] == 1
    assert ok(api.get("/api/items-rate-changed?ws=gat1"))["count"] == 0

    checked = ok(api.post(f"/api/items/{toor['id']}/rate-checked"))
    assert checked["rate_changed_at"] is None and flag(api, toor["id"]) is None
    with SessionLocal() as s:  # marking it checked is in the audit log like any change
        assert s.scalar(select(AuditLog).where(AuditLog.record_id == toor["id"], AuditLog.action == "update",
                                               AuditLog.new.contains('"rate_changed_at": null')))

    june = ok(api.get(rates))[0]
    ok(api.post(rates, json={"effective_from": "2026-06-01", "rate": 115}))  # the same date's rate edited
    assert flag(api, toor["id"]) == (110, 115, "2026-06-01")
    ok(api.post(f"/api/items/{toor['id']}/rate-checked"))
    ok(api.delete(f"/api/item-rates/{june['id']}"))  # deleted: the May rate is back in force
    assert flag(api, toor["id"]) == (115, 100, "2026-06-01")
    ok(api.post(f"/api/items/{toor['id']}/rate-checked"))

    ok(api.put(f"/api/items/{toor['id']}", json={"name": "Toor dal", "category": "dry", "rate": 100,
                                                  "rate_from": "2026-07-01"}))
    assert flag(api, toor["id"]) is None  # saving the item with the rate in force changes nothing
    ok(api.put(f"/api/items/{toor['id']}", json={"name": "Toor dal", "category": "dry", "rate": 105,
                                                  "rate_from": "2026-07-01"}))
    assert flag(api, toor["id"]) == (100, 105, "2026-07-01")
    ok(api.post(f"/api/items/{toor['id']}/rate-checked"))

    sheet = rate_sheet([["TOOR DAL", "0713", 5, 1, "KG", 105, None], ["NEW POHA", "1904", 5, 1, "KG", 50, None]])
    ok(upload(api, sheet, "2026-08-01"))  # same rate, and a new item's first rate: nothing flagged
    assert ok(api.get("/api/items-rate-changed?ws=canteen"))["count"] == 0
    sheet = rate_sheet([["TOOR DAL", "0713", 5, 1, "KG", 120, None], ["NEW POHA", "1904", 5, 1, "KG", 50, None]])
    ok(upload(api, sheet, "2026-09-01"))
    assert flag(api, toor["id"]) == (105, 120, "2026-09-01")
    assert ok(api.get("/api/items-rate-changed?ws=canteen"))["count"] == 1


def test_only_the_owner_marks_a_rate_checked(api):
    toor = item(api, "Toor dal", "dry", rate=100)
    ok(api.post(f"/api/items/{toor['id']}/rates", json={"effective_from": "2026-06-01", "rate": 110}))
    ok(api.post("/api/users", json={"username": "vinay", "name": "Vinay", "password": "secret2", "role": "accounts"}))
    token = ok(api.post("/api/auth/login", json={"username": "vinay", "password": "secret2"}))["token"]
    r = api.post(f"/api/items/{toor['id']}/rate-checked", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403 and flag(api, toor["id"]) == (100, 110, "2026-06-01")
