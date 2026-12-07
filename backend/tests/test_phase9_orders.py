from sqlalchemy import text

from app.db import SessionLocal, create_tables
from test_phase1 import api, ok  # noqa: F401  (fixture)
from test_phase5 import ORD, groq, mail, masters  # noqa: F401  (mail: fixture)


def wet_item(api, vendor_id=None):
    return ok(api.post("/api/items", json={"name": "PANEER", "category": "wet", "unit": "KG", "gst_rate": 5,
                                           "rate": 300, "rate_from": "2026-04-01", "default_vendor_id": vendor_id}))


def order(jails, lines, number="1"):
    return {"number": number, "order_date": "2026-12-05", "project_id": jails["YCJ"], "lines": lines}


def test_vendor_remembered_per_item(api):
    jails, biscuit, toor, a, b = masters(api)  # toor's default vendor: a
    ok(api.post(ORD, json=order(jails, [{"item_id": toor["id"], "qty": 5, "vendor_id": b["id"]},
                                        {"item_id": biscuit["id"], "qty": 2}])))
    items = {i["id"]: i for i in ok(api.get("/api/items"))}
    assert items[toor["id"]]["default_vendor_id"] == b["id"]
    assert items[biscuit["id"]]["default_vendor_id"] is None  # no vendor on the line: nothing changes
    buying = ok(api.get(f"/api/ws/canteen/item-buying?ids={toor['id']}"))
    assert buying[toor["id"]]["vendor_id"] == b["id"]  # the next order pre-fills it


def test_mixed_order_and_filter(api, mail):
    jails, biscuit, toor, a, b = masters(api)
    paneer = wet_item(api)
    o = ok(api.post(ORD, json=order(jails, [{"item_id": biscuit["id"], "qty": 2, "vendor_id": b["id"]},
                                            {"item_id": paneer["id"], "qty": 3, "vendor_id": a["id"]}])))
    assert o["category"] == "mixed" and [l["category"] for l in o["lines"]] == ["dry", "wet"]
    dry = ok(api.post(ORD, json=order(jails, [{"item_id": paneer["id"], "category": "dry", "qty": 1}], "2")))
    assert dry["category"] == "dry"  # picked by hand on the line
    assert {r["number"] for r in ok(api.get(f"{ORD}?category=wet"))} == {"1"}
    assert {r["number"] for r in ok(api.get(f"{ORD}?category=dry"))} == {"1", "2"}
    o = ok(api.put(f"{ORD}/{o['id']}", json=order(jails, [{"item_id": paneer["id"], "qty": 3, "vendor_id": a["id"]}])))
    assert o["category"] == "wet"
    wet_in_gat1 = order(jails, [{"item_id": paneer["id"], "category": "wet", "qty": 1}], "3")
    assert api.post("/api/ws/gat1/demand-orders", json=wet_in_gat1).status_code == 400  # Gat 1 is ration only
    # vendor PDFs and emails still work on a mixed order
    o = ok(api.put(f"{ORD}/{o['id']}", json=order(jails, [{"item_id": biscuit["id"], "qty": 2, "vendor_id": b["id"]},
                                                          {"item_id": paneer["id"], "qty": 3, "vendor_id": a["id"]}])))
    assert api.get(f"{ORD}/{o['id']}/pdf").status_code == 200
    ok(api.put("/api/settings", json={"gmail_user": "orders@example.com", "gmail_app_password": "pw"}))
    assert sorted(ok(api.post(f"{ORD}/{o['id']}/send", json={}))["sent"]) == ["Balaji Food Traders", "Shivleela Traders"]


def test_old_lines_take_their_orders_type(api):
    jails, biscuit, toor, a, b = masters(api)
    o = ok(api.post(ORD, json={**order(jails, [{"item_id": biscuit["id"], "qty": 2}]), "category": "wet"}))
    assert o["lines"][0]["category"] == "wet"  # an older app's order-wide type
    engine = SessionLocal.kw["bind"]
    with engine.begin() as c:  # the table as an older version of the app made it
        c.execute(text("ALTER TABLE canteen.demand_lines DROP COLUMN category"))
    create_tables(engine)  # what the next start does
    assert ok(api.get(f"{ORD}/{o['id']}"))["lines"][0]["category"] == "wet"


def test_ai_draft_line_types(api, monkeypatch):
    jails, biscuit, toor, a, b = masters(api)
    wet_item(api)
    ok(api.put("/api/settings", json={"groq_api_key": "gsk_not_a_real_key"}))
    # items in the prompt, by name: BISCUIT, PANEER, TOOR DAL
    groq(monkeypatch, {"order_no": "9", "lines": [{"written": "biscuit", "qty": 1, "item": 1, "sure": True},
                                                  {"written": "paneer", "qty": 2, "item": 2, "sure": True},
                                                  {"written": "soap", "qty": 1, "item": None, "sure": False}]})
    draft = ok(api.post(f"{ORD}/read", json={"text": "biscuit 1, paneer 2, soap 1"}))
    assert [l["category"] for l in draft["lines"]] == ["dry", "wet", None] and draft["category"] == "mixed"
