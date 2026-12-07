import base64
import io
import zipfile

import openpyxl

from test_phase1 import api, ok  # noqa: F401  (fixture)
from test_phase2 import add_dc, setup_masters
from test_phase5 import mail  # noqa: F401  (fixture)

DC = "/api/ws/canteen/challans"


def test_delivery_to_round_trip(api):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item, delivery_to="  Canteen No. 2  "))
    assert dc["delivery_to"] == "Canteen No. 2"
    assert ok(api.get(f"{DC}/{dc['id']}/documents"))["challan"]["delivery_to"] == "Canteen No. 2"
    ok(add_dc(api, jails, item, delivery_to="Main gate"))
    ok(add_dc(api, jails, item))
    assert ok(api.get("/api/ws/canteen/challan-delivery-to")) == ["Canteen No. 2", "Main gate"]

    # an edit from the version it started from keeps working; blank clears it
    body = {"date": "2026-11-20", "project_id": jails["YCJ"], "delivery_to": "",
            "lines": [{"item_id": item["id"], "delivered": 2800, "accepted": 1800}]}
    edited = ok(api.put(f"{DC}/{dc['id']}", json=body, headers={"If-Match": dc["version"]}))
    assert edited["delivery_to"] is None and edited["version"] != dc["version"]
    assert api.put(f"{DC}/{dc['id']}", json=body, headers={"If-Match": dc["version"]}).status_code == 409

    sheet = openpyxl.load_workbook(io.BytesIO(api.get("/api/ws/canteen/challans-export").content)).active
    head = [c.value for c in sheet[1]]
    assert head[3] == "Delivery to" and "Main gate" in [r[3] for r in sheet.iter_rows(min_row=2, values_only=True)]


def test_empty_delivery_to_keeps_old_versions(api):
    # an outbox edit saved before delivery_to existed carries a version hashed without that key
    from app.db import workspace_session
    from app.masters import snapshot
    from app.models import Challan
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item))
    with workspace_session("canteen") as db:
        c = db.get(Challan, dc["id"])
        assert "delivery_to" not in snapshot(c, c.lines)


def test_cc_override_and_clearing(api):
    jails, item = setup_masters(api)
    dc = ok(add_dc(api, jails, item))  # delivered 2800, accepted 1800
    assert dc["lines"][0]["cc"] == 1000 and dc["cc_value"] == 100000
    line = {"id": dc["lines"][0]["id"], "item_id": item["id"], "delivered": 2800, "accepted": 1800}
    body = {"date": "2026-11-20", "project_id": jails["YCJ"], "lines": [{**line, "cc_qty": 400}]}
    dc = ok(api.put(f"{DC}/{dc['id']}", json=body))
    assert (dc["lines"][0]["cc_qty"], dc["lines"][0]["cc"], dc["cc_value"]) == (400, 400, 40000)
    body["lines"] = [{**line, "cc_qty": ""}]  # the box cleared: worked out again
    dc = ok(api.put(f"{DC}/{dc['id']}", json=body))
    assert (dc["lines"][0]["cc_qty"], dc["lines"][0]["cc"]) == (None, 1000)


def big_dc(api):
    """DC 1 prints as NCCF's full challan plus two company challans (Rs 1,89,000 with GST; three on delivered qty)."""
    jails, item = setup_masters(api)
    one = ok(add_dc(api, jails, item, order_no="ORD/7", delivery_to="Canteen"))
    two = ok(add_dc(api, jails, item, order_no="ORD/8",
                    lines=[{"item_id": item["id"], "delivered": 10}]))
    return one, two


def test_zip_of_pdfs(api):
    one, two = big_dc(api)
    r = api.post(f"{DC}/pdfs", json={"ids": [one["id"], two["id"]], "columns": {"company": ["sr"]}})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    docs = ok(api.get(f"{DC}/{one['id']}/documents"))["documents"] + ok(api.get(f"{DC}/{two['id']}/documents"))["documents"]
    assert z.namelist() == [f"{d['file_name']}.pdf" for d in docs] == [
        "DC1_11-26_NCCF_ORD-7.pdf", "DC1-1_11-26_Raghav Enterprises_ORD-7.pdf", "DC1-2_11-26_Raghav Enterprises_ORD-7.pdf",
        "DC2_11-26_NCCF_ORD-8.pdf", "DC2-1_11-26_Raghav Enterprises_ORD-8.pdf"]
    assert all(z.read(n).startswith(b"%PDF") for n in z.namelist())
    # the same files one by one, for Share
    files = ok(api.post(f"{DC}/pdf-files", json={"ids": [one["id"], two["id"]]}))
    assert [f["name"] for f in files] == z.namelist()
    assert base64.b64decode(files[0]["pdf"]).startswith(b"%PDF")


def test_email_with_each_challan_attached(api, mail):
    one, two = big_dc(api)
    body = {"ids": [two["id"]], "to": "office@example.com"}
    assert api.post(f"{DC}/email", json=body).status_code == 400  # no Gmail set up yet
    ok(api.put("/api/settings", json={"gmail_user": "orders@example.com", "gmail_app_password": "pw"}))
    assert api.post(f"{DC}/email", json={**body, "to": "not an email"}).status_code == 422
    r = ok(api.post(f"{DC}/email", json={**body, "ids": [one["id"], two["id"]], "basis": "delivered"}))
    assert r["to"] == "office@example.com" and len(r["files"]) == 6
    (msg,) = mail.sent
    assert (msg["From"], msg["To"]) == ("orders@example.com", "office@example.com")
    files = [(p.get_filename(), p.get_content_type()) for p in msg.iter_attachments()]
    assert files == [(n, "application/pdf") for n in r["files"]] and files[0][0] == "DC1_11-26_NCCF_ORD-7.pdf"


def test_unknown_ids_refused(api, mail):
    one, _ = big_dc(api)
    for path, extra in (("pdfs", {}), ("email", {"to": "office@example.com"})):
        r = api.post(f"{DC}/{path}", json={"ids": [one["id"], "no-such-dc"], **extra})
        assert r.status_code == 404 and "no longer exists" in r.text
        assert api.post(f"{DC}/{path}", json={"ids": [], **extra}).status_code == 422
    assert not mail.sent
