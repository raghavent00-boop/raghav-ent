from pathlib import Path

import pytest

from test_phase1 import api, ok  # noqa: F401  (fixture)

WORKBOOKS = Path(__file__).resolve().parents[3] / "refrece"


def funds(api):
    return {f["name"]: f for f in ok(api.get("/api/funds"))}


def setup_masters(api):
    vendor = ok(api.post("/api/parties", json={"name": "Balaji Food Traders", "type": "vendor", "opening_balance": -500}))
    toor = ok(api.post("/api/items", json={"name": "TOOR DAL", "category": "dry", "unit": "KG", "gst_rate": 5}))
    return vendor, toor


def test_funds_entries_and_ledger(api):
    f = funds(api)
    assert set(f) == {"Raghav Enterprises bank", "Rama Enterprises bank", "Petty cash"}
    raghav, petty = f["Raghav Enterprises bank"]["id"], f["Petty cash"]["id"]
    ok(api.put(f"/api/funds/{raghav}", json={"name": "Raghav Enterprises bank", "kind": "bank",
                                              "opening_balance": 1000, "opening_date": "2026-09-01"}))
    entry = lambda **kw: api.post("/api/entries", json={"fund_id": raghav, **kw})  # noqa: E731
    ok(entry(date="2026-09-02", kind="receipt", amount=5000, name="ASCENT HOTEL", mode="NEFT"))
    ok(entry(date="2026-09-03", kind="transfer", amount=2500, to_fund_id=petty, name="VINAY PATIL"))
    ok(entry(date="2026-10-01", kind="payment", amount=700, name="ZOMATO"))
    ok(api.post("/api/entries", json={"fund_id": petty, "date": "2026-09-04", "kind": "expense", "amount": 640,
                                      "name": "XCELLENT XEROX", "against": "PRINT", "expense_type": "stationery",
                                      "given_by": "Vinay", "ordered_by": "Kunal sir"}))
    f = funds(api)
    assert f["Raghav Enterprises bank"]["balance"] == 1000 + 5000 - 2500 - 700
    assert f["Petty cash"]["balance"] == 2500 - 640  # a transfer is not an expense

    oct_ = ok(api.get(f"/api/entries?fund_id={raghav}&month=2026-10"))
    assert oct_["opening"] == 3500 and oct_["closing"] == 2800 and oct_["entries"][0]["balance"] == 2800
    sep_petty = ok(api.get(f"/api/entries?fund_id={petty}&month=2026-09"))
    assert [e["signed"] for e in sep_petty["entries"]] == [2500, -640]
    assert [e["kind"] for e in ok(api.get("/api/entries?kind=expense"))["entries"]] == ["expense"]

    assert entry(date="2026-09-05", kind="transfer", amount=1, to_fund_id=raghav).status_code == 400
    assert entry(date="2026-09-05", kind="payment", amount=1).status_code == 400  # paid to whom?
    assert entry(date="2026-09-05", kind="payment", amount=-1, name="X").status_code == 422
    assert api.delete(f"/api/funds/{raghav}").status_code == 409  # has entries
    r = api.get(f"/api/entries-export?fund_id={raghav}&month=2026-09")
    assert r.status_code == 200 and "Payment sheet 2026-09.xlsx" in r.headers["content-disposition"]


def test_purchase_bills_map_vendor_names(api):
    vendor, toor = setup_masters(api)
    bill = lambda no, lines, **kw: api.post("/api/ws/canteen/purchase-bills", json={  # noqa: E731
        "party_id": vendor["id"], "bill_no": no, "date": "2026-11-06", "lines": lines, **kw})
    b1 = ok(bill("966", [{"vendor_item": "Tur Dal Premium", "item_id": toor["id"], "qty": 10, "rate": 100}],
                 round_off=-0.5))
    assert b1["total"] == 1049.5 and b1["unmatched"] == 0 and b1["lines"][0]["gst_rate"] == 5
    # the pick above taught the mapping: next time the vendor's name alone finds the item
    b2 = ok(bill("967", [{"vendor_item": "TUR DAL PREMIUM", "qty": 1, "rate": 100},
                         {"vendor_item": "toor dal", "qty": 1, "rate": 100},
                         {"vendor_item": "Mystery Masala", "qty": 2, "rate": 50}]))
    assert [l["item_name"] for l in b2["lines"]] == ["TOOR DAL", "TOOR DAL", None] and b2["unmatched"] == 1
    assert bill("966", [{"vendor_item": "x", "qty": 1, "rate": 1}]).status_code == 409
    assert ok(api.get("/api/ws/gat1/purchase-bills")) == []  # workspaces stay apart

    # edit keeps one bill; lines replaced
    b2 = ok(api.put(f"/api/ws/canteen/purchase-bills/{b2['id']}", json={
        "party_id": vendor["id"], "bill_no": "967", "date": "2026-11-07",
        "lines": [{"vendor_item": "Mystery Masala", "qty": 2, "rate": 50}]}))
    assert b2["total"] == 100 and len(ok(api.get("/api/ws/canteen/purchase-bills?month=2026-11"))) == 2

    raghav = funds(api)["Raghav Enterprises bank"]["id"]
    pay = ok(api.post("/api/entries", json={"fund_id": raghav, "date": "2026-11-23", "kind": "payment", "amount": 1000,
                                            "workspace": "canteen", "bill_id": b1["id"], "mode": "NEFT", "ref_no": "UTR1"}))
    assert pay["party"] == "Balaji Food Traders" and pay["bill_no"] == "966"
    listed = {b["bill_no"]: b for b in ok(api.get("/api/ws/canteen/purchase-bills"))}
    assert listed["966"]["paid"] == 1000 and listed["966"]["balance"] == 49.5
    pending = ok(api.get("/api/pending-payments"))
    assert pending["vendors"] == [{"party_id": vendor["id"], "name": "Balaji Food Traders", "opening": 500,
                                   "billed": 1149.5, "returned": 0, "paid": 1000,
                                   "pending": 649.5}]
    assert api.delete(f"/api/ws/canteen/purchase-bills/{b1['id']}").status_code == 409
    r = api.get("/api/ws/canteen/purchase-bills-export?month=2026-11")
    assert r.status_code == 200


def test_attachments(api):
    r = ok(api.post("/api/attachments", files={"file": ("bill.pdf", b"%PDF-1.4 test")}))
    got = api.get(f"/api/attachments/{r['name']}")
    assert got.status_code == 200 and got.content == b"%PDF-1.4 test"
    assert api.post("/api/attachments", files={"file": ("x.exe", b"MZ")}).status_code == 400
    assert api.get("/api/attachments/..%2Fglobal.db").status_code in (404, 422)


@pytest.mark.skipif(not (WORKBOOKS / "SEP-2026.xlsx").exists(), reason="reference workbooks not here")
def test_old_money_sheets_balance(api):
    load = lambda name: ok(api.post("/api/import/challan-workbook",  # noqa: E731
                                    files={"file": (name, (WORKBOOKS / name).read_bytes())}))["money"]
    sep = {r["sheet"]: r for r in load("SEP-2026.xlsx")}
    # done when: the Sep 2026 payment sheet and daily expense balances match
    raghav, rama, petty = sep["PAYMENTSHEET Raghav Enterprises"], sep["PAYMENTSHEET Rama Enterprises"], sep["DAILY EXPENSE"]
    assert raghav["balance"] == raghav["sheet_balance"] == 544.66
    assert petty["balance"] == petty["sheet_balance"] == 6484
    assert rama["paired"] == 4 and petty["paired"] == 2  # transfers and top-ups seen on both sides
    assert not any("the entries give" in n for r in sep.values() for n in r["notes"])
    oct_ = {r["sheet"]: r for r in load("OCT-2026.xlsx")}
    nov = {r["sheet"]: r for r in load("NOV-2026.xlsx")}
    assert oct_["DAILY EXPENSE"]["balance"] == 18460 and nov["DAILY EXPENSE"]["balance"] == 32674
    assert any("same UTR" in n for n in nov["PAYMENTSHEET Rama Enterprises"]["notes"])
    assert "already loaded" in load("SEP-2026.xlsx")[0]["notes"][0]
    xerox = ok(api.get("/api/entries?kind=expense&month=2026-09"))["entries"][0]
    assert xerox["name"] == "XCELLENT XEROX" and xerox["expense_type"] == "stationery"
