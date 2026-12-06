import pytest

from app.models import CHECKLIST
from app.reports import REPORTS, inr
from test_phase1 import api, ok  # noqa: F401  (pytest fixture)
from test_phase2 import WORKBOOKS, add_dc, setup_masters

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_inr_groups_the_indian_way():
    assert inr(1234567.5) == "₹12,34,567.50" and inr(-999) == "-₹999.00" and inr(0) == "₹0.00"


def test_dashboards_reports_and_checklist(api):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item))  # 2800 delivered, 1800 accepted, at 100
    ok(api.put(f"/api/ws/canteen/challans/{dc['id']}", json={
        "date": "2026-11-20", "order_no": "ORD/7", "project_id": jails["YCJ"], "category": "dry",
        "lines": [{"item_id": item["id"], "delivered": 2800, "accepted": 1800, "final": 2000, "purchase_rate": 80}]}))

    d = ok(api.get("/api/ws/canteen/dashboard?month=2026-11"))
    assert (d["sales"], d["bought"], d["cost"], d["margin"]) == (200000, 224000, 160000, 20)
    assert d["cc"] == 100000 and d["cc_pending"] == 100000 and d["not_invoiced"] == 200000
    assert d["by_day"] == [{"date": "2026-11-20", "sales": 200000}] and d["months"] == ["2026-11"]
    assert d["split"] == [{"jail": "YCJ", "category": "dry", "sales": 200000, "margin": 20}]
    overall = ok(api.get("/api/dashboard?month=2026-11"))
    assert overall["sales"] == 200000 and overall["workspaces"]["gat1"]["sales"] == 0 and overall["split"] == d["split"]

    listed = ok(api.get("/api/ws/canteen/reports"))
    assert {r["key"] for r in listed} == set(REPORTS) and len(listed) == 18
    vendor = ok(api.post("/api/parties", json={"name": "Charu Traders", "type": "vendor"}))
    dates = "start=2026-11-01&end=2026-11-30"
    for r in listed:
        q = f"{dates}&party_id={vendor['id']}"
        out = ok(api.get(f"/api/ws/canteen/reports/{r['key']}?{q}"))
        assert out["heads"] and all(len(row) == len(out["heads"]) for row in out["rows"]), r["key"]
        x = api.get(f"/api/ws/canteen/reports/{r['key']}?{q}&excel=true")
        assert x.status_code == 200 and x.headers["content-type"] == XLSX, r["key"]

    margin = ok(api.get(f"/api/ws/canteen/reports/item-margin?{dates}"))
    assert margin["rows"][0][2:] == [2000, 200000, 160000, 40000, 20, 0]
    cc = ok(api.get(f"/api/ws/canteen/reports/cc?{dates}"))
    assert cc["total"][9] == 100000
    assert api.get("/api/ws/canteen/reports/party-statement").status_code == 400  # needs a party
    assert api.get(f"/api/ws/canteen/reports/sale?start=2026-11-30&end=2026-11-01").status_code == 400
    assert api.get("/api/ws/canteen/reports/nope").status_code == 404

    assert ok(api.get("/api/checklist?month=2026-11")) == {"tasks": list(CHECKLIST), "ticks": {}}
    for done in (True, True, False, True):  # ticking twice is harmless
        ok(api.put("/api/checklist", json={"day": "2026-11-20", "task": 3, "done": done}))
    ok(api.put("/api/checklist", json={"day": "2026-11-20", "task": 12, "done": True}))
    assert ok(api.get("/api/checklist?month=2026-11"))["ticks"] == {"2026-11-20": [3, 12]}
    assert api.put("/api/checklist", json={"day": "2026-11-20", "task": 13, "done": True}).status_code == 422
    assert api.get("/api/checklist-export?month=2026-11").headers["content-type"] == XLSX


@pytest.mark.skipif(not (WORKBOOKS / "SEP-2026.xlsx").exists(), reason="reference workbooks not here")
def test_september_matches_the_sheets(api):
    ok(api.post("/api/items/import-rate-sheet", data={"effective_from": "2026-04-01"},
                files={"file": ("NOV-2026.xlsx", (WORKBOOKS / "NOV-2026.xlsx").read_bytes())}))
    ok(api.post("/api/import/challan-workbook",
                files={"file": ("SEP-2026.xlsx", (WORKBOOKS / "SEP-2026.xlsx").read_bytes())}))
    sep = "start=2026-09-01&end=2026-09-30"

    def month_row(ws, extra=""):
        rows = ok(api.get(f"/api/ws/{ws}/reports/monthly?{sep}{extra}"))["rows"]
        assert len(rows) == 1
        return dict(zip(("delivered", "accepted", "final", "adj", "cc", "bought"), rows[0][2:8]))

    assert abs(ok(api.get("/api/dashboard?month=2026-09"))["workspaces"]["canteen"]["sales"] - 10190117.2) < 0.01  # OVERALL
    gat1 = month_row("gat1")
    assert (gat1["final"], gat1["accepted"], gat1["adj"]) == (8449224, 7734494, 714730)
    gat2 = month_row("gat2")
    assert (gat2["delivered"], gat2["accepted"], gat2["final"]) == (3174680.6, 3101980.6, 4010915.6)
    ycj = next(p["id"] for p in ok(api.get("/api/projects")) if p["code"] == "YCJ")
    dry = month_row("canteen", f"&project_id={ycj}&category=dry")
    assert (dry["final"], dry["delivered"], dry["accepted"]) == (8172485.95, 11006013.2, 7882403.7)
    assert abs(dry["bought"] - 6946301.30) < 5  # sheet's TOTAL PURCHASE; the sheet rounds each line
