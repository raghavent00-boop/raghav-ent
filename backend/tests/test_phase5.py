import io
import json as jsonlib

import httpx
import openpyxl
import pytest
from fpdf import FPDF
from PIL import Image

from sqlalchemy import text

from app import ai, orders
from app.db import SessionLocal
from test_phase1 import api, ok  # noqa: F401  (fixture)
from test_phase2 import add_dc, setup_masters

ORD = "/api/ws/canteen/demand-orders"


class FakeGroq:
    """Stands in for the AI: hands back the given answers in turn and keeps each request."""

    def __init__(self, *answers):
        self.answers, self.calls, self.sent_to = list(answers), [], []

    def __call__(self, url, json, headers, timeout):
        self.calls.append(json)
        self.sent_to.append((url, headers["Authorization"]))
        reply = "<think>reading</think>" + jsonlib.dumps(self.answers.pop(0), ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]}, request=httpx.Request("POST", url))

    def images(self, n=0):
        return [p for p in self.calls[n]["messages"][0]["content"] if p["type"] == "image_url"]


class FakeSMTP:
    sent: list = []
    logins: list = []

    def __init__(self, host, port, timeout):
        assert (host, port) == ("smtp.gmail.com", 465)

    def login(self, user, password):
        FakeSMTP.logins.append((user, password))

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


@pytest.fixture
def mail(monkeypatch):
    FakeSMTP.sent, FakeSMTP.logins = [], []
    monkeypatch.setattr(orders.smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


def groq(monkeypatch, *answers) -> FakeGroq:
    fake = FakeGroq(*answers)
    monkeypatch.setattr(ai.httpx, "post", fake)
    return fake


def upload(api, name: str, content: bytes) -> str:
    return ok(api.post("/api/attachments", files={"file": (name, content)}))["name"]


def photo() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1800), "white").save(buf, "PNG")
    return buf.getvalue()


def masters(api):
    jails, biscuit = setup_masters(api)  # BISCUIT, Rs 100
    a = ok(api.post("/api/parties", json={"name": "Balaji Food Traders", "type": "vendor", "email": "balaji@example.com"}))
    b = ok(api.post("/api/parties", json={"name": "Shivleela Traders", "type": "vendor", "gstin": "27ABCDE1234F1Z5",
                                          "email": "shivleela@example.com"}))
    toor = ok(api.post("/api/items", json={"name": "TOOR DAL", "category": "dry", "unit": "KG", "gst_rate": 5,
                                           "default_vendor_id": a["id"], "rate": 150, "rate_from": "2026-04-01"}))
    ok(api.post("/api/ws/canteen/purchase-bills", json={"party_id": b["id"], "bill_no": "S-1", "date": "2026-11-02", "lines": [
        {"vendor_item": "Marie Biscuit", "item_id": biscuit["id"], "qty": 10, "rate": 80},
        {"vendor_item": "Tur Dal", "item_id": toor["id"], "qty": 1, "rate": 120}]}))
    return jails, biscuit, toor, a, b


def test_settings_keep_secrets(api, mail):
    assert ok(api.get("/api/settings"))["groq_api_key"] is False
    assert api.post("/api/settings/test-email").status_code == 400  # no Gmail yet
    s = ok(api.put("/api/settings", json={"gmail_user": "orders@example.com", "gmail_app_password": "abcd efgh ijkl mnop",
                                          "groq_api_key": "gsk_not_a_real_key"}))
    assert (s["gmail_user"], s["gmail_app_password"], s["groq_api_key"]) == ("orders@example.com", True, True)
    ok(api.put("/api/settings", json={"groq_model": "some/model"}))  # leaves the others alone
    assert ok(api.get("/api/settings"))["groq_api_key"] is True
    assert ok(api.post("/api/settings/test-email"))["to"] == "orders@example.com"
    assert mail.logins == [("orders@example.com", "abcdefghijklmnop")] and mail.sent[0]["To"] == "orders@example.com"
    with SessionLocal() as db:
        logged = " ".join(str(r) for r in db.execute(text("select old, new from audit_log where table_name = 'settings'")))
    assert "gsk_not_a_real_key" not in logged and "abcdefghijklmnop" not in logged and "orders@example.com" in logged
    ok(api.put("/api/settings", json={"groq_api_key": ""}))
    assert ok(api.get("/api/settings"))["groq_api_key"] is False


def test_vercel_ai_gateway(api, monkeypatch):
    monkeypatch.delenv("AI_GATEWAY_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    ok(api.put("/api/settings", json={"groq_api_key": "gsk_not_a_real_key", "groq_model": "some/model"}))
    s = ok(api.put("/api/settings", json={"ai_provider": "vercel"}))  # the Groq key must not go to Vercel
    assert (s["ai_provider"], s["groq_api_key"], s["groq_model"]) == ("vercel", False, None)
    assert s["default_models"]["vercel"] == "google/gemini-2.5-flash"
    r = api.post(f"{ORD}/read", json={"text": "toor dal 5 kg"})
    assert r.status_code == 400 and "Vercel AI Gateway API key" in r.json()["detail"]
    ok(api.put("/api/settings", json={"groq_api_key": "vck_not_a_real_key"}))
    fake = groq(monkeypatch, {"order_no": "7", "lines": [{"written": "toor dal", "qty": 5, "item": None, "sure": False}]})
    assert ok(api.post(f"{ORD}/read", json={"text": "toor dal 5 kg"}))["number"] == "7"
    assert fake.sent_to == [("https://ai-gateway.vercel.sh/v1/chat/completions", "Bearer vck_not_a_real_key")]
    assert fake.calls[0]["model"] == "google/gemini-2.5-flash"
    assert api.put("/api/settings", json={"ai_provider": "openai"}).status_code == 422
    s = ok(api.put("/api/settings", json={"ai_provider": "groq", "groq_api_key": "gsk_new_key"}))  # a key sent along stays
    assert (s["ai_provider"], s["groq_api_key"]) == ("groq", True)
    fake = groq(monkeypatch, {"order_no": "8", "lines": []})
    ok(api.post(f"{ORD}/read", json={"text": "toor dal 5 kg"}))
    assert fake.sent_to == [("https://api.groq.com/openai/v1/chat/completions", "Bearer gsk_new_key")]
    assert fake.calls[0]["model"] == "qwen/qwen3.8-27b"
    with SessionLocal() as db:  # a name saved by hand that the app doesn't know: Groq, and the page still opens
        db.execute(text("update settings set value = 'openai' where key = 'ai_provider'"))
        db.commit()
    assert ok(api.get("/api/settings"))["ai_provider"] is None


def test_order_photo_to_vendor_emails(api, mail, monkeypatch):
    jails, biscuit, toor, a, b = masters(api)
    pic = upload(api, "order.jpg", photo())
    assert api.post(f"{ORD}/read", json={"attachment": pic}).status_code == 400  # no Groq key yet
    ok(api.put("/api/settings", json={"groq_api_key": "gsk_not_a_real_key"}))
    fake = groq(monkeypatch, {
        "order_no": "जा.क्र./१२३", "order_date": "०५/१२/२०२६", "jail": "YCJ",
        "lines": [{"written": "मारी बिस्कीट", "qty": "१०", "unit": "नग", "item": 1, "sure": True},
                  {"written": "तूर डाळ", "qty": 5, "unit": "kg", "item": 2, "sure": False},
                  {"written": "साबण", "qty": 2, "item": None, "sure": False}]})
    draft = ok(api.post(f"{ORD}/read", json={"attachment": pic}))
    assert "1. BISCUIT (NOS)" in fake.calls[0]["messages"][0]["content"][0]["text"] and len(fake.images()) == 1
    assert (draft["number"], draft["order_date"], draft["project_id"], draft["category"]) == \
        ("जा.क्र./123", "2026-12-05", jails["YCJ"], "dry")
    assert [(l["item_id"], l["qty"], l["sure"], l["vendor_id"]) for l in draft["lines"]] == [
        (biscuit["id"], 10, True, b["id"]),  # vendor: who supplied it last
        (toor["id"], 5, False, a["id"]),  # the item's default vendor; unsure, so orange
        (None, 2, False, None)]

    body = {**draft, "lines": draft["lines"][:2]}
    o = ok(api.post(ORD, json=body))
    assert o["due_date"] == "2026-12-12" and o["unsure"] == 1 and o["status"] == "pending"
    line = o["lines"][0]
    assert (line["rate"], line["purchase_rate"], line["margin"], line["vendor"]) == (100, 80, 20, "Shivleela Traders")
    assert [(v["vendor"], v["state"]) for v in o["vendors"]] == [("Balaji Food Traders", "not sent"), ("Shivleela Traders", "not sent")]
    assert api.post(ORD, json=body).status_code == 409  # same jail, same number
    buying = ok(api.get(f"/api/ws/canteen/item-buying?ids={toor['id']}&ids={biscuit['id']}"))
    assert buying[toor["id"]] == {"purchase_rate": 120, "vendor_id": a["id"]} and buying[biscuit["id"]]["vendor_id"] == b["id"]

    pdf = api.get(f"{ORD}/{o['id']}/pdf?vendor_id={b['id']}")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "05-12-2026_YCJ_Dec-2026_Shivleela Traders_" in pdf.headers["content-disposition"]
    assert api.get(f"{ORD}/{o['id']}/pdf").status_code == 200  # every vendor, a page each

    assert "line 2" in api.post(f"{ORD}/{o['id']}/send", json={}).json()["detail"]  # orange line not checked
    lines = [{**l, "sure": True} for l in body["lines"]]
    ok(api.put(f"{ORD}/{o['id']}", json={**body, "lines": lines}))
    assert "Add the Gmail" in api.post(f"{ORD}/{o['id']}/send", json={}).json()["detail"]
    ok(api.put("/api/settings", json={"gmail_user": "orders@example.com", "gmail_app_password": "pw"}))
    sent = ok(api.post(f"{ORD}/{o['id']}/send", json={}))
    assert sorted(sent["sent"]) == ["Balaji Food Traders", "Shivleela Traders"]
    assert {v["state"] for v in sent["vendors"]} == {"sent"}
    to_b = next(m for m in mail.sent if m["To"] == "shivleela@example.com")
    assert to_b["Subject"].startswith("Order जा.क्र./123 - YCJ, deliver by 12-12-2026")
    assert "BISCUIT - 10 NOS" in to_b.get_body(("plain",)).get_content() and "TOOR" not in to_b.get_body(("plain",)).get_content()
    assert [p.get_filename() for p in to_b.iter_attachments()][0].startswith("05-12-2026_YCJ_Dec-2026_Shivleela Traders_")
    assert api.post(f"{ORD}/{o['id']}/send", json={}).status_code == 400  # nothing changed

    # biscuits move to Balaji: Balaji gets a corrected order, Shivleela a cancellation
    moved = [{**lines[0], "vendor_id": a["id"]}, lines[1]]
    o = ok(api.put(f"{ORD}/{o['id']}", json={**body, "lines": moved}))
    assert {v["vendor"]: v["state"] for v in o["vendors"]} == {"Balaji Food Traders": "changed", "Shivleela Traders": "changed"}
    mail.sent.clear()
    ok(api.post(f"{ORD}/{o['id']}/send", json={}))
    subjects = {m["To"]: m["Subject"] for m in mail.sent}
    assert subjects["balaji@example.com"].startswith("Corrected order") and subjects["shivleela@example.com"].startswith("Cancelled order")
    o = ok(api.get(f"{ORD}/{o['id']}"))
    assert [(v["vendor"], v["lines"], v["state"]) for v in o["vendors"]] == [("Balaji Food Traders", 2, "sent")]
    assert len(o["emails"]) == 4

    # the jail's way of writing biscuits is remembered for the next order
    groq(monkeypatch, {"order_no": "124", "lines": [{"written": "मारी  बिस्कीट", "qty": 3, "item": None, "sure": False}]})
    again = ok(api.post(f"{ORD}/read", json={"text": "मारी बिस्कीट ३"}))
    assert (again["lines"][0]["item_id"], again["lines"][0]["sure"]) == (biscuit["id"], True)

    ok(add_dc(api, jails, biscuit, order_no=o["number"], date="2026-12-08",
              lines=[{"item_id": biscuit["id"], "delivered": 10}]))
    listed = ok(api.get(f"{ORD}?month=2026-12&status_is=partial"))
    assert [r["status"] for r in listed] == ["partial"] and listed[0]["unsent"] == 0
    rows = [list(r) for r in openpyxl.load_workbook(io.BytesIO(api.get("/api/ws/canteen/demand-orders-export").content)).active.iter_rows(values_only=True)]
    assert rows[1][4:] == ["BISCUIT", "मारी बिस्कीट", 10, "NOS", "Balaji Food Traders", 10, "partial"]
    assert ok(api.get("/api/ws/canteen/demand-order-months")) == ["2026-12"]
    assert ok(api.get("/api/ws/gat1/demand-orders")) == []
    assert api.post("/api/ws/gat1/demand-orders", json=body).status_code == 400  # dry goods are Canteen's
    ok(api.delete(f"{ORD}/{o['id']}"))


def test_bill_pdf_read(api, monkeypatch):
    jails, biscuit, toor, a, b = masters(api)
    ok(api.put("/api/settings", json={"groq_api_key": "gsk_not_a_real_key"}))
    doc = FPDF()
    for _ in range(2):
        doc.add_page()
    pdf = upload(api, "bill.pdf", bytes(doc.output()))
    fake = groq(monkeypatch, {
        "vendor": "SHIVLEELA TRADERS PUNE", "gstin": "27abcde1234f1z5", "buyer": "RAMA ENTERPRISES", "bill_no": "S-2",
        "date": "03-12-2026", "round_off": "-0.20",
        "lines": [{"name": "Tur Dal", "qty": 4, "rate": 118, "gst_rate": 5, "item": None, "sure": False},
                  {"name": "Parle Marie 70g", "qty": "12", "rate": "80", "gst_rate": 5, "item": 1, "sure": True}]})
    bill = ok(api.post("/api/ws/canteen/purchase-bills/read", json={"attachment": pdf}))
    assert len(fake.images()) == 2  # both pages in one request
    companies = {c["name"]: c["id"] for c in ok(api.get("/api/companies"))}
    assert (bill["party_id"], bill["company_id"], bill["bill_no"], bill["date"], bill["round_off"]) == \
        (b["id"], companies["Rama Enterprises"], "S-2", "2026-12-03", -0.2)
    tur, marie = bill["lines"]
    assert (tur["item_id"], tur["sure"]) == (toor["id"], True)  # Shivleela's own name, learnt from bill S-1
    assert (marie["item_id"], marie["qty"], marie["rate"], marie["sure"]) == (biscuit["id"], 12, 80, True)
    assert api.post("/api/ws/canteen/purchase-bills/read", json={"attachment": "0" * 32 + ".pdf"}).status_code == 404
