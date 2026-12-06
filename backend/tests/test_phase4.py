import io
from pathlib import Path

import openpyxl
import pytest

from test_phase1 import api, ok  # noqa: F401  (fixture)
from test_phase2 import add_dc, setup_masters

WORKBOOKS = Path(__file__).resolve().parents[3] / "refrece"
INV = "/api/ws/canteen/sale-invoices"


def parties(api):
    return {p["name"]: p for p in ok(api.get("/api/parties"))}


def sheet(r) -> list[list]:
    assert r.status_code == 200, r.text
    return [list(row) for row in openpyxl.load_workbook(io.BytesIO(r.content)).active.iter_rows(values_only=True)]


def test_invoice_from_dcs_share_and_payment_in(api):
    jails, item = setup_masters(api)  # Biscuit, Rs 100 + 5% GST
    a = ok(add_dc(api, jails, item, lines=[{"item_id": item["id"], "delivered": 30, "accepted": 30, "final": 25}]))
    b = ok(add_dc(api, jails, item, date="2026-11-22", lines=[{"item_id": item["id"], "delivered": 10}]))
    picks = ok(api.get("/api/ws/canteen/invoice-challans?month=2026-11"))
    assert [(c["number"], c["final_value"], c["invoice"]) for c in picks] == [(a["number"], 2500, None), (b["number"], 1000, None)]
    lines = ok(api.get(f"/api/ws/canteen/invoice-challans/lines?ids={a['id']}&ids={b['id']}"))
    assert [(l["item_name"], l["qty"], l["rate"]) for l in lines] == [("BISCUIT", 35, 100)]  # final qty, merged

    nccf = parties(api)["NCCF"]
    body = {"number": "Nccf/26-27/01305", "date": "2026-11-30", "challan_ids": [a["id"], b["id"]],
            "lines": [{"item_id": l["item_id"], "qty": l["qty"], "rate": l["rate"]} for l in lines]}
    inv = ok(api.post(INV, json=body))
    # as on the OVERALL sheet: Raghav invoice = amount - 6%, to be returned = 12%
    assert (inv["taxable"], inv["gst"], inv["total"]) == (3500, 175, 3675)
    assert (inv["raghav"], inv["to_return"], inv["net"]) == (3290, 420, 2870)
    assert inv["billing"] == "NCCF" and len(inv["challans"]) == 2 and inv["lines"][0]["gst_rate"] == 5
    assert ok(api.get(f"{INV}/{inv['id']}"))["dc_count"] == 2
    ok(api.put(f"{INV}/{inv['id']}", json=body))  # re-saving with the same DCs is fine
    assert api.post(INV, json={**body, "number": "Nccf/26-27/01306"}).status_code == 409  # DC on another invoice
    assert api.post(INV, json={**body, "challan_ids": []}).status_code == 409  # same number
    assert ok(api.get(f"/api/ws/canteen/sale-invoice-number?billing_id={nccf['id']}"))["number"] == "Nccf/26-27/01306"
    assert ok(api.get("/api/ws/canteen/invoice-challans"))[0]["invoice"] == "Nccf/26-27/01305"

    cn = ok(api.post(INV, json={"kind": "return", "number": "1", "date": "2026-12-02", "against_id": inv["id"],
                                "lines": [{"item_id": item["id"], "qty": 1, "rate": 100}]}))
    assert cn["against"] == "Nccf/26-27/01305" and cn["total"] == 105
    assert ok(api.get(INV))[0]["balance"] == 3675 - 105

    funds = {f["name"]: f["id"] for f in ok(api.get("/api/funds"))}
    pay = {"date": "2026-12-10", "fund_id": funds["Raghav Enterprises bank"], "mode": "CHEQUE", "ref_no": "004512",
           "lines": [{"invoice_id": inv["id"], "amount": 3570, "tds": 4, "gst": 175},
                     {"invoice_no": "PN/YOJ/59", "amount": 57859, "tds": 53, "gst": 5334}]}  # from before the app
    p = ok(api.post("/api/ws/canteen/payments-in", json=pay))
    assert p["cheque"] == 3570 - 179 + 52472 and p["lines"][1]["invoice_id"] is None
    receipt = ok(api.get("/api/entries?kind=receipt"))["entries"][0]
    assert receipt["amount"] == p["cheque"] and receipt["name"] == "NCCF" and receipt["workspace"] == "canteen"
    assert api.delete(f"/api/entries/{receipt['id']}").status_code == 409  # change it on Payment-In
    assert ok(api.get(INV))[0]["balance"] == 0
    assert api.delete(f"{INV}/{inv['id']}").status_code == 409
    bad = {**pay, "lines": [{"invoice_no": "X", "amount": 10, "tds": 5, "gst": 5}]}
    assert api.post("/api/ws/canteen/payments-in", json=bad).status_code == 400
    rows = sheet(api.get("/api/ws/canteen/payments-in-export?month=2026-12"))
    assert rows[-1][-1] == p["cheque"]

    ok(api.put(f"/api/ws/canteen/payments-in/{p['id']}", json={**pay, "fund_id": None}))  # already on the sheet
    assert ok(api.get("/api/entries?kind=receipt"))["entries"] == []
    ok(api.delete(f"/api/ws/canteen/payments-in/{p['id']}"))
    overall = sheet(api.get("/api/ws/canteen/sale-invoices-export?month=2026-11"))
    assert overall[0][:7] == ["SR NO", "Invoice no", "Date", "Billed to", "Jail", "DCs", "Amount"]
    assert overall[-1][6] == 3500 and overall[-1][9] == 3290
    assert ok(api.get("/api/ws/gat1/sale-invoices")) == []


def test_purchase_orders_returns_and_vyapar_files(api):
    vendor = ok(api.post("/api/parties", json={"name": "Balaji Food Traders", "type": "vendor", "gstin": "27ABCDE1234F1Z5"}))
    toor = ok(api.post("/api/items", json={"name": "TOOR DAL", "category": "dry", "unit": "KG", "gst_rate": 5}))
    line = {"item_id": toor["id"], "qty": 10, "rate": 100}
    o1 = ok(api.post("/api/ws/canteen/purchase-docs/order", json={"party_id": vendor["id"], "date": "2026-11-05", "lines": [line]}))
    o2 = ok(api.post("/api/ws/canteen/purchase-docs/order", json={"party_id": vendor["id"], "date": "2026-11-06", "lines": [line]}))
    assert (o1["number"], o2["number"], o1["total"]) == ("1", "2", 1050)

    bill = ok(api.post("/api/ws/canteen/purchase-bills", json={"party_id": vendor["id"], "bill_no": "966", "date": "2026-11-07",
                                                                "lines": [{"vendor_item": "Tur Dal", "item_id": toor["id"], "qty": 10, "rate": 100}]}))
    ret = ok(api.post("/api/ws/canteen/purchase-docs/return", json={"party_id": vendor["id"], "date": "2026-11-09",
                                                                     "bill_id": bill["id"], "lines": [{**line, "qty": 2}]}))
    assert ret["bill_no"] == "966" and ret["total"] == 210
    assert ok(api.get("/api/ws/canteen/purchase-bills"))[0]["balance"] == 1050 - 210
    assert ok(api.get("/api/pending-payments"))["vendors"][0]["pending"] == 840
    assert api.delete(f"/api/ws/canteen/purchase-bills/{bill['id']}").status_code == 409
    assert api.post("/api/ws/canteen/purchase-docs/order", json={"party_id": vendor["id"], "date": "2026-11-05",
                                                                  "bill_id": bill["id"], "lines": [line]}).status_code == 400
    assert api.get(f"/api/ws/canteen/purchase-docs/return/{o1['id']}").status_code == 404  # an order, not a return

    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item, lines=[{"item_id": item["id"], "delivered": 3}]))
    ok(api.post(INV, json={"number": "PN/YCJ/00145", "date": "2026-11-30", "challan_ids": [dc["id"]],
                           "billing_id": parties(api)["M.P. Bhutada"]["id"], "round_off": -0.5,
                           "lines": [{"item_id": item["id"], "qty": 3, "rate": 100}]}))
    sales = sheet(api.get("/api/ws/canteen/vyapar-export?what=sales&month=2026-11"))
    assert sales[0][:5] == ["Reference No", "Invoice Date", "Party Name", "Sales Ledger", "Name of Item"]
    assert sales[1] == ["PN/YCJ/00145", "30-11-2026", "M.P. Bhutada", "Local Sales GST 5%", "BISCUIT", 3, 100, 300,
                        None, "Maharashtra", 7.5, 7.5, 0, 315]
    assert sales[2][4] == "Round Off" and sales[2][7] == -0.5
    buys = sheet(api.get("/api/ws/canteen/vyapar-export?what=purchases&month=2026-11"))
    assert buys[1][:5] == ["966", "07-11-2026", "Balaji Food Traders", "Local Purchase GST 5%", "TOOR DAL"]
    assert buys[1][8] == "27ABCDE1234F1Z5"
    assert len(sheet(api.get("/api/ws/canteen/vyapar-export?what=purchase-returns"))) == 2
    assert sheet(api.get("/api/ws/canteen/purchase-docs-export/order"))[2][0] == "2"


@pytest.mark.skipif(not (WORKBOOKS / "SEP-2026.xlsx").exists(), reason="reference workbooks not here")
def test_month_invoices_match_overall(api):
    """Done when: invoice totals match the OVERALL sheets. Which DCs went on which of a month's four
    invoices is not on the sheets, so one invoice per month takes all its canteen DCs."""
    for name in ("SEP-2026.xlsx", "OCT-2026.xlsx"):
        ok(api.post("/api/import/challan-workbook", files={"file": (name, (WORKBOOKS / name).read_bytes())}))
    totals = {}
    for month in ("2026-09", "2026-10"):
        ids = [c["id"] for c in ok(api.get(f"/api/ws/canteen/invoice-challans?month={month}"))]
        q = "&".join(f"ids={i}" for i in ids)
        lines = ok(api.get(f"/api/ws/canteen/invoice-challans/lines?{q}"))
        inv = ok(api.post(INV, json={"number": f"ALL-{month}", "date": f"{month}-28", "challan_ids": ids,
                                     "lines": [{k: l[k] for k in ("item_id", "qty", "rate", "gst_rate")} for l in lines]}))
        totals[month] = inv
    sep = totals["2026-09"]
    # SEP OVERALL, whose invoice amounts are in whole rupees: the DCs come to 10,190,117.20
    for k, sheet_value in (("taxable", 10190117), ("raghav", 9578709.98), ("to_return", 1222814.04)):
        assert abs(sep[k] - sheet_value) < 1, k
    assert totals["2026-10"]["taxable"] == 10902985.6 - 45000  # OCT OVERALL has Rs 45,000 not on any DC
