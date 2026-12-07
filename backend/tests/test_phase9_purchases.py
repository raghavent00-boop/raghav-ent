import io

import openpyxl

from test_phase1 import api, ok  # noqa: F401  (fixture)

LINE = {"vendor_item": "Tomato", "qty": 1, "rate": 10}


def vendor(api, name="Sai Vegetables"):
    return ok(api.post("/api/parties", json={"name": name, "type": "vendor"}))["id"]


def bill(api, ws, party_id, **kw):
    return api.post(f"/api/ws/{ws}/purchase-bills", json={"party_id": party_id, "date": "2026-12-01",
                                                          "lines": [LINE], **kw})


def test_gat2_bills_number_themselves(api):
    v, w = vendor(api), vendor(api, "Ram Bhaji")
    G2 = "/api/ws/gat2/purchase-bill-defaults"
    assert ok(api.get(G2))["bill_no"] == "1"
    assert ok(bill(api, "gat2", v))["bill_no"] == "1"
    assert ok(bill(api, "gat2", v, bill_no=""))["bill_no"] == "2"
    ok(bill(api, "gat2", w, bill_no="10"))  # a gap: the next is after the highest
    ok(bill(api, "gat2", w, bill_no="A-99"))  # not a whole number: ignored
    ok(bill(api, "gat2", w, bill_no="12.5"))
    assert ok(api.get(G2))["bill_no"] == "11"
    b = ok(bill(api, "gat2", v))
    assert b["bill_no"] == "11"
    # editing with the number blank keeps the bill's own number
    edited = ok(api.put(f"/api/ws/gat2/purchase-bills/{b['id']}", json={"party_id": v, "date": "2026-12-02", "lines": [LINE]}))
    assert edited["bill_no"] == "11"
    # one sequence across vendors: two forms both showing 12 cannot both save it
    ok(bill(api, "gat2", v, bill_no="12"))
    r = bill(api, "gat2", w, bill_no="12")
    assert r.status_code == 409 and "13" in r.json()["detail"]

    # canteen and Gat 1 still need the vendor's number
    for ws in ("canteen", "gat1"):
        assert ok(api.get(f"/api/ws/{ws}/purchase-bill-defaults"))["bill_no"] is None
        assert bill(api, ws, v).status_code == 400
        assert bill(api, ws, v, bill_no=" ").status_code == 400
        assert ok(bill(api, ws, v, bill_no="S-1"))["bill_no"] == "S-1"


def test_purchased_for(api):
    v = vendor(api)
    jails = {p["code"]: p["id"] for p in ok(api.get("/api/projects"))}
    assert ok(api.get("/api/ws/canteen/purchase-bill-defaults"))["project_id"] is None
    b = ok(bill(api, "canteen", v, bill_no="1", project_id=jails["YOJ"]))
    assert (b["project_id"], b["jail"]) == (jails["YOJ"], "YOJ")
    ok(bill(api, "canteen", v, bill_no="2"))  # no jail: the default stays the last one named
    assert ok(api.get("/api/ws/canteen/purchase-bill-defaults"))["project_id"] == jails["YOJ"]
    assert ok(api.get(f"/api/ws/canteen/purchase-bills/{b['id']}"))["project_id"] == jails["YOJ"]
    assert [x["jail"] for x in ok(api.get("/api/ws/canteen/purchase-bills"))] == ["YOJ", None]
    assert bill(api, "canteen", v, bill_no="3", project_id="nope").status_code == 404

    r = api.get("/api/ws/canteen/purchase-bills-export")
    rows = list(openpyxl.load_workbook(io.BytesIO(r.content)).active.values)
    col = rows[0].index("Purchased for")
    assert [x[col] for x in rows[1:] if x[0]] == ["YOJ", None]


def test_supply_to_on_purchase_orders(api):
    v = vendor(api)
    item = ok(api.post("/api/items", json={"name": "TOMATO", "category": "vegetable", "unit": "KG", "gst_rate": 0}))
    body = {"party_id": v, "date": "2026-12-01", "lines": [{"item_id": item["id"], "qty": 5, "rate": 20}]}
    o = ok(api.post("/api/ws/gat2/purchase-docs/order", json={**body, "supply_to": "Yerwada Central Jail"}))
    assert o["supply_to"] == "Yerwada Central Jail"
    assert ok(api.get(f"/api/ws/gat2/purchase-docs/order/{o['id']}"))["supply_to"] == "Yerwada Central Jail"
    o = ok(api.put(f"/api/ws/gat2/purchase-docs/order/{o['id']}", json={**body, "supply_to": ""}))
    assert o["supply_to"] is None
