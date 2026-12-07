import math
from decimal import Decimal
from pathlib import Path

import pytest

from sqlalchemy import select

from app.challans import LIMIT, line_value, split
from app.db import SessionLocal
from app.models import AuditLog
from test_phase1 import api, ok  # noqa: F401  (pytest fixture)


def setup_masters(api):
    jails = {p["code"]: p["id"] for p in ok(api.get("/api/projects"))}
    item = ok(api.post("/api/items", json={"name": "Biscuit", "category": "dry", "unit": "NOS", "gst_rate": 5,
                                           "rate": 100, "rate_from": "2026-04-01"}))
    return jails, item


def add_dc(api, jails, item, ws="canteen", **extra):
    body = {"date": "2026-11-20", "order_no": "ORD/7", "project_id": jails["YCJ"], "category": "dry",
            "lines": [{"item_id": item["id"], "delivered": 2800, "accepted": 1800}], **extra}
    return api.post(f"/api/ws/{ws}/challans", json=body)


def test_one_canteen_dc_carries_dry_and_wet(api):
    jails, biscuit = setup_masters(api)
    fish = ok(api.post("/api/items", json={"name": "Fish", "category": "wet", "unit": "KG", "gst_rate": 0,
                                           "rate": 300, "rate_from": "2026-04-01"}))
    body = {"date": "2026-11-20", "project_id": jails["YCJ"], "lines": [
        {"item_id": biscuit["id"], "delivered": 10},  # no type given: the item's
        {"item_id": fish["id"], "delivered": 2},
        {"item_id": biscuit["id"], "delivered": 1, "category": "wet"}]}  # switched by hand
    dc = ok(api.post("/api/ws/canteen/challans", json=body))
    assert dc["category"] == "mixed" and [l["category"] for l in dc["lines"]] == ["dry", "wet", "wet"]

    # the list shows it under dry and under wet; reports count each line under its own type
    for cat in ("dry", "wet"):
        assert [c["number"] for c in ok(api.get(f"/api/ws/canteen/challans?category={cat}"))] == [dc["number"]]
    split = {s["category"]: s["sales"] for s in ok(api.get("/api/ws/canteen/dashboard?month=2026-11"))["split"]}
    assert split == {"dry": 1000, "wet": 700}

    # all one type again: the DC is that type; a type the workspace doesn't have is refused
    body["lines"] = body["lines"][:1]
    assert ok(api.put(f"/api/ws/canteen/challans/{dc['id']}", json=body))["category"] == "dry"
    body["lines"][0]["category"] = "ration"
    assert api.post("/api/ws/canteen/challans", json=body).status_code == 400


def test_split_keeps_each_challan_under_the_limit():
    lines = [("a", Decimal(700), Decimal("99.5"), Decimal(18), Decimal(1)),
             ("b", Decimal("1234.567"), Decimal(82), Decimal(0), Decimal("0.001")),
             ("c", Decimal(3), Decimal(40000), Decimal(12), Decimal(1))]
    parts = split(lines)
    for part in parts:
        assert sum(sum(line_value(q, r, g)) for k, q in part for kk, _, r, g, _ in lines if kk == k) <= LIMIT
    for key, qty, *_ in lines:
        assert sum(q for part in parts for k, q in part if k == key) == qty  # nothing lost or added
    assert all(q == q.to_integral() for part in parts for k, q in part if k != "b")  # NOS stay whole
    total = sum(sum(line_value(q, r, g)) for key, q, r, g, _ in lines)
    assert len(parts) == math.ceil(total / LIMIT)  # as few challans as the limit allows


def test_dc_prints_as_nccf_plus_company_challans(api):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item))
    assert dc["number"] == 1 and dc["challan_count"] == {"delivered": 4, "final": 3}
    assert dc["lines"][0]["gst_rate"] == 5 and dc["lines"][0]["rate"] == 100  # from the item
    assert dc["cc_value"] == 100000  # (2800 - 1800) x 100, GST not on CC

    docs = ok(api.get(f"/api/ws/canteen/challans/{dc['id']}/documents?basis=delivered"))["documents"]
    nccf, *raghav = docs
    assert (nccf["vendor"], nccf["number"], nccf["total"]) == ("NCCF", "DC1", 294000)
    assert nccf["file_name"] == "DC1_11-26_NCCF_ORD-7"
    assert [d["number"] for d in raghav] == ["DC1-1", "DC1-2", "DC1-3"]
    assert all(d["vendor"] == "Raghav Enterprises" and d["total"] <= 99997 for d in raghav)
    assert sum(d["lines"][0]["qty"] for d in raghav) == 2800
    assert sum(d["total"] for d in raghav) == 294000

    final = ok(api.get(f"/api/ws/canteen/challans/{dc['id']}/documents"))["documents"]
    assert final[0]["total"] == 189000 and len(final) == 3  # accepted 1800 when no final qty

    r = api.get(f"/api/ws/canteen/challans/{dc['id']}/excel?basis=delivered&doc=2")
    assert r.status_code == 200 and "DC1-2_11-26_Raghav Enterprises_ORD-7.xlsx" in r.headers["content-disposition"]


def test_edit_keeps_number_and_lines(api):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item))
    line = dc["lines"][0]
    other = ok(api.post("/api/items", json={"name": "Rawa", "category": "dry", "unit": "KG", "gst_rate": 0,
                                            "rate": 67, "rate_from": "2026-04-01"}))
    body = {"date": "2026-11-21", "project_id": jails["YCJ"], "category": "dry",
            "lines": [{"id": line["id"], "item_id": item["id"], "delivered": 2800, "accepted": 2800, "final": 2900},
                      {"item_id": other["id"], "delivered": 10.5}]}
    edited = ok(api.put(f"/api/ws/canteen/challans/{dc['id']}", json=body))
    assert edited["number"] == 1 and edited["lines"][0]["id"] == line["id"]
    assert edited["lines"][1]["accepted"] == 10.5 and edited["lines"][1]["rate"] == 67
    assert edited["final_value"] == 290000 + 703.5 and edited["cc_value"] == 0

    body["lines"] = body["lines"][1:]
    ok(api.put(f"/api/ws/canteen/challans/{dc['id']}", json=body))
    with SessionLocal() as s:  # the removed line is in the audit log, with its workspace
        log = s.scalar(select(AuditLog).where(AuditLog.record_id == line["id"], AuditLog.action == "delete"))
        assert log.table_name == "challan_lines" and log.workspace == "canteen"


def test_challan_checks(api):
    jails, item = setup_masters(api)
    assert add_dc(api, jails, item, category="ration").status_code == 400  # canteen is dry or wet
    assert add_dc(api, jails, item, ws="gat2", project_id=jails["YOJ"], category="vegetable").status_code == 400
    assert add_dc(api, jails, item, ws="nope").status_code == 422
    ok(add_dc(api, jails, item, number=5))
    assert add_dc(api, jails, item, number=5).status_code == 409
    assert ok(add_dc(api, jails, item))["number"] == 6
    no_rate = ok(api.post("/api/items", json={"name": "Naral", "category": "wet"}))
    r = add_dc(api, jails, no_rate, lines=[{"item_id": no_rate["id"], "delivered": 4}])
    assert r.status_code == 400 and "no rate" in r.json()["detail"]


def test_workspaces_are_separate(api):
    jails, item = setup_masters(api)
    ok(add_dc(api, jails, item))
    rice = ok(api.post("/api/items", json={"name": "Rice", "category": "ration", "rate": 40, "rate_from": "2026-04-01"}))
    gat1 = ok(add_dc(api, jails, rice, ws="gat1", category="ration"))
    assert gat1["number"] == 1
    assert len(ok(api.get("/api/ws/canteen/challans"))) == 1
    assert len(ok(api.get("/api/ws/gat1/challans"))) == 1
    assert ok(api.get("/api/ws/gat2/challans")) == []
    assert ok(api.get("/api/ws/canteen/challan-months")) == ["2026-11"]


def test_cc_report_and_settlements(api):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item))
    ok(add_dc(api, jails, item, date="2026-10-05",
              lines=[{"item_id": item["id"], "delivered": 10, "accepted": 4}]))
    ok(add_dc(api, jails, item, date="2026-10-06", lines=[{"item_id": item["id"], "delivered": 3}]))  # no CC

    cc = ok(api.get("/api/ws/canteen/cc?month=2026-11"))
    assert [x["cc"] for x in cc["lines"]] == [1000] and cc["total"] == 100000 and cc["outstanding"] == 100600

    line_id = dc["lines"][0]["id"]
    assert ok(api.put(f"/api/ws/canteen/challan-lines/{line_id}/cc", json={"cc_qty": 900}))["cc"] == 900
    ok(api.post("/api/ws/canteen/cc-settlements",
                json={"date": "2026-11-30", "project_id": jails["YCJ"], "amount": 50000, "remark": "Cheque"}))
    cc = ok(api.get("/api/ws/canteen/cc?month=2026-11"))
    assert cc["lines"][0]["overridden"] and cc["total"] == 90000 and cc["settled"] == 50000
    assert cc["outstanding"] == 90000 + 600 - 50000
    assert ok(api.get(f"/api/ws/canteen/cc?project_id={jails['YOJ']}"))["lines"] == []

    ok(api.put(f"/api/ws/canteen/challan-lines/{line_id}/cc", json={"cc_qty": 0}))  # "not CC"
    assert ok(api.get("/api/ws/canteen/cc?month=2026-11"))["lines"][0]["cc"] == 0  # still listed, to undo
    assert api.get("/api/ws/canteen/cc-export?month=2026-11").status_code == 200
    assert api.get("/api/ws/canteen/challans-export?month=2026-11").status_code == 200


WORKBOOKS = Path(__file__).resolve().parents[3] / "refrece"


@pytest.mark.skipif(not (WORKBOOKS / "SEP-2026.xlsx").exists(), reason="reference workbooks not here")
def test_old_workbooks_load_as_challans_and_cc(api):
    def load(name):
        return ok(api.post("/api/import/challan-workbook", files={"file": (name, (WORKBOOKS / name).read_bytes())}))

    ok(api.post("/api/items/import-rate-sheet", data={"effective_from": "2026-04-01"},
                files={"file": ("NOV-2026.xlsx", (WORKBOOKS / "NOV-2026.xlsx").read_bytes())}))
    sep = load("SEP-2026.xlsx")
    sheets = {s["sheet"]: s for s in sep["sheets"]}
    assert (sheets["YCJ DRY CANTEEN"]["challans"], sheets["YCJ DRY CANTEEN"]["lines"]) == (50, 179)
    assert sheets["YCJ RATION"]["challans"] == 12  # ration dates every row: one DC per day
    assert sep["settlements"] == [{"jail": "YCJ", "date": "2026-09-30", "amount": 1400000}]
    assert "CHAI PATTI" in sep["items_added"]

    jail = next(p["id"] for p in ok(api.get("/api/projects")) if p["code"] == "YCJ")
    cc = ok(api.get(f"/api/ws/canteen/cc?month=2026-09&project_id={jail}"))
    assert sum(x["cc_value"] for x in cc["lines"] if x["category"] == "dry") == 3123609.5
    assert cc["settled"] == 1400000

    oct_ = load("OCT-2026.xlsx")
    assert "CHAHAPATTI" not in oct_["items_added"] and "TOORDAL" not in oct_["items_added"]  # same items
    numbers = {c["number"] for c in ok(api.get("/api/ws/canteen/challans?month=2026-10"))}
    assert {1915, 1916, 1918} <= numbers  # the jail's DC numbers from the sheet

    yoj = next(s for s in load("NOV-2026.xlsx")["sheets"] if s["sheet"] == "YOJ DRY CANTEEN")
    assert (yoj["challans"], yoj["lines"]) == (1, 105)  # every row dated 24/11: one delivery
    again = load("SEP-2026.xlsx")
    assert all(s["challans"] == 0 for s in again["sheets"]) and again["settlements"] == []
