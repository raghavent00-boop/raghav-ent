import uuid

from fastapi.testclient import TestClient

from app.main import create_app
from test_phase1 import api, ok  # noqa: F401  (pytest fixture)
from test_phase2 import add_dc, setup_masters
from test_phase3 import funds
from test_phase3 import setup_masters as vendor_and_item


def test_a_dc_saved_offline_gets_its_number_once(api):
    jails, item = setup_masters(api)
    ok(add_dc(api, jails, item, number=7))
    rid = str(uuid.uuid4())
    body = {"date": "2026-11-21", "project_id": jails["YCJ"], "category": "dry",
            "lines": [{"item_id": item["id"], "delivered": 10}]}
    first = ok(api.post("/api/ws/canteen/challans", json=body, headers={"X-Record-Id": rid}))
    assert first["id"] == rid and first["number"] == 8  # no number typed: the next one, given when it arrives
    again = ok(api.post("/api/ws/canteen/challans", json=body, headers={"X-Record-Id": rid}))  # the outbox sent it twice
    assert again["id"] == rid and again["number"] == 8
    assert len(ok(api.get("/api/ws/canteen/challans"))) == 2
    assert api.post("/api/ws/canteen/challans", json=body, headers={"X-Record-Id": "not-a-uuid"}).status_code == 422


def test_an_edit_from_an_old_version_shows_both(api):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item))
    assert ok(api.get(f"/api/ws/canteen/challans/{dc['id']}"))["version"] == dc["version"]  # same before and after a reload
    body = {"number": dc["number"], "date": "2026-11-20", "project_id": jails["YCJ"], "category": "dry",
            "lines": [{"id": dc["lines"][0]["id"], "item_id": item["id"], "delivered": 2800, "accepted": 2000}]}
    path = f"/api/ws/canteen/challans/{dc['id']}"
    theirs = ok(api.put(path, json=body, headers={"If-Match": dc["version"]}))  # someone else, online
    assert theirs["version"] != dc["version"]

    mine = {**body, "remark": "edited offline", "lines": [{**body["lines"][0], "accepted": 1500}]}
    r = api.put(path, json=mine, headers={"If-Match": dc["version"]})  # my offline edit, from the old version
    assert r.status_code == 409
    current = r.json()["detail"]["current"]
    assert current["lines"][0]["accepted"] == 2000 and current["number"] == dc["number"]
    assert "created_at" not in current
    kept = ok(api.put(path, json=mine))  # "keep mine": sent again without a version
    assert kept["remark"] == "edited offline" and kept["lines"][0]["accepted"] == 1500


def test_bills_and_money_entries_take_device_ids_and_versions(api):
    vendor, toor = vendor_and_item(api)
    rid = str(uuid.uuid4())
    bill = {"party_id": vendor["id"], "bill_no": "B1", "date": "2026-11-06",
            "lines": [{"vendor_item": "Tur Dal", "item_id": toor["id"], "qty": 10, "rate": 100}]}
    b = ok(api.post("/api/ws/canteen/purchase-bills", json=bill, headers={"X-Record-Id": rid}))
    assert ok(api.post("/api/ws/canteen/purchase-bills", json=bill, headers={"X-Record-Id": rid}))["id"] == b["id"] == rid
    assert ok(api.get(f"/api/ws/canteen/purchase-bills/{rid}"))["version"] == b["version"]
    ok(api.put(f"/api/ws/canteen/purchase-bills/{rid}", json={**bill, "remark": "x"}, headers={"If-Match": b["version"]}))
    assert api.put(f"/api/ws/canteen/purchase-bills/{rid}", json=bill, headers={"If-Match": b["version"]}).status_code == 409

    petty = funds(api)["Petty cash"]["id"]
    rid = str(uuid.uuid4())
    spend = {"fund_id": petty, "date": "2026-11-06", "kind": "expense", "amount": 640, "name": "TEMPO"}
    e = ok(api.post("/api/entries", json=spend, headers={"X-Record-Id": rid}))
    ok(api.post("/api/entries", json=spend, headers={"X-Record-Id": rid}))
    listed = [x for x in ok(api.get("/api/entries?kind=expense"))["entries"] if x["id"] == rid]
    assert len(listed) == 1 and listed[0]["version"] == e["version"]
    ok(api.put(f"/api/entries/{rid}", json={**spend, "amount": 700}, headers={"If-Match": e["version"]}))
    r = api.put(f"/api/entries/{rid}", json={**spend, "amount": 800}, headers={"If-Match": e["version"]})
    assert r.status_code == 409 and r.json()["detail"]["current"]["amount"] == 700


def test_the_server_also_serves_the_website(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>app</html>")
    (dist / "assets" / "a.js").write_text("js")
    with TestClient(create_app(tmp_path / "data", dist)) as c:
        assert c.get("/canteen/challans").text == "<html>app</html>"  # a page of the app
        assert c.get("/assets/a.js").text == "js"
        assert c.get("/../main.py").text == "<html>app</html>"  # nothing outside the website
        assert c.get("/api/nope").status_code == 404 and c.get("/api/items").status_code == 401
