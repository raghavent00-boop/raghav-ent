"""Phase 5: a jail's demand orders, the vendor bringing each item, and each vendor's part of the order
emailed from the business Gmail (app password) with a PDF. A change after sending shows as unsent, and sending
again mails a corrected (or cancelled) order to each vendor it touches.
Settings (Gmail account, AI provider, key and model) live here too; secret ones are never sent back."""
import datetime as dt
import json
import os
import re
import smtplib
from collections import defaultdict
from decimal import Decimal
from email.message import EmailMessage
from email.utils import formataddr
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from fpdf import FPDF
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .auth import current_user, get_db, owner_only
from .challans import Month, by_name, month_range, names, ws_db
from .excel import xlsx_response
from .masters import Clean, commit, load, rate_on, row, ws_item, ws_items
from .models import (WS_CATEGORIES, Challan, ChallanLine, Company, DemandLine, DemandOrder, Item, OrderEmail,
                     OrderItemName, Party, Project, PurchaseBill, PurchaseLine, Setting, User)

router = APIRouter(prefix="/api")

# provider: (name, chat completions URL, default model that reads photos and answers in JSON, server env key)
PROVIDERS = {
    "groq": ("Groq", "https://api.groq.com/openai/v1/chat/completions", "qwen/qwen3.8-27b", "GROQ_API_KEY"),
    "vercel": ("Vercel AI Gateway", "https://ai-gateway.vercel.sh/v1/chat/completions", "google/gemini-2.5-flash",
               "AI_GATEWAY_API_KEY"),
}
# groq_api_key / groq_model hold the key and model of whichever provider is picked (named before Vercel came in)
SETTINGS = {"gmail_user": False, "gmail_app_password": True, "ai_provider": False, "groq_api_key": True,
            "groq_model": False}  # key: secret


# ---- settings ----

def setting(db: Session, key: str) -> str | None:
    s = db.scalar(select(Setting).where(Setting.key == key))
    return s.value if s and s.value else None


def provider(name: str | None) -> tuple[str, str, str, str]:
    return PROVIDERS.get(name or "groq", PROVIDERS["groq"])  # nothing or an unknown name saved: Groq


class SettingsIn(BaseModel):
    """Only the fields sent change; a secret sent blank is removed."""

    gmail_user: str | None = Field(None, max_length=150, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")
    gmail_app_password: str | None = Field(None, max_length=100)
    ai_provider: Literal["groq", "vercel"] | None = None
    groq_api_key: str | None = Field(None, max_length=200)
    groq_model: str | None = Field(None, max_length=100)


@router.get("/settings")
def get_settings(_: User = Depends(current_user), db: Session = Depends(get_db)):
    saved = {s.key: s.value for s in db.scalars(select(Setting))}
    out = {k: bool(saved.get(k)) if secret else saved.get(k) for k, secret in SETTINGS.items()}
    if out["ai_provider"] not in PROVIDERS:
        out["ai_provider"] = None
    env = provider(out["ai_provider"])[3]
    return {**out, "ai_key_from_env": bool(os.environ.get(env)), "default_models": {k: p[2] for k, p in PROVIDERS.items()}}


@router.put("/settings")
def put_settings(data: SettingsIn, user: User = Depends(owner_only), db: Session = Depends(get_db)):
    changes = data.model_dump(exclude_unset=True)
    if "ai_provider" in changes and provider(changes["ai_provider"]) != provider(setting(db, "ai_provider")):
        # one key slot: a key saved for one provider must never be sent to another
        changes = {"groq_api_key": "", "groq_model": "", **changes}
    for key, value in changes.items():
        value = re.sub(r"\s", "", value or "") if SETTINGS[key] else (value or "").strip()  # app passwords come spaced
        s = db.scalar(select(Setting).where(Setting.key == key)) or Setting(key=key, secret=SETTINGS[key])
        s.value = value or None
        db.add(s)
    commit(db, "setting")
    return get_settings(user, db)


def gmail(db: Session) -> tuple[str, str]:
    user, password = setting(db, "gmail_user"), setting(db, "gmail_app_password")
    if not (user and password):
        raise HTTPException(400, "Add the Gmail address and its app password under Settings → Email & AI")
    return user, password


def smtp(db: Session) -> tuple[str, smtplib.SMTP_SSL]:
    user, password = gmail(db)
    try:
        server = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30)
        server.login(user, password)
    except smtplib.SMTPAuthenticationError:
        raise HTTPException(400, "Gmail refused the login: check the address, and use an app password "
                                 "(Google account → Security → App passwords), not the account password") from None
    except (OSError, smtplib.SMTPException) as e:
        raise HTTPException(502, f"Could not reach Gmail: {e}") from None
    return user, server


def quit_quietly(server: smtplib.SMTP_SSL):
    try:
        server.quit()
    except (OSError, smtplib.SMTPException):
        pass


@router.post("/settings/test-email")
def test_email(_: User = Depends(owner_only), db: Session = Depends(get_db)):
    """Sends a short email to the business Gmail itself."""
    user, server = smtp(db)
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Test from the jail supply app", user, user
    msg.set_content("Vendor orders will be sent from this address.")
    try:
        server.send_message(msg)
    except smtplib.SMTPException as e:
        raise HTTPException(502, f"Gmail did not send it: {e}") from None
    finally:
        quit_quietly(server)
    return {"to": user}


# ---- shapes ----

class DLineIn(Clean):
    written: str | None = Field(None, max_length=300)  # as on the jail's order
    item_id: str | None = None
    category: Literal["dry", "wet", "ration", "vegetable"] | None = None  # blank: the order's, else the item's
    qty: Decimal = Field(ge=0)
    vendor_id: str | None = None
    sure: bool = True  # False: the AI's guess, not checked yet
    remark: str | None = None


class OrderIn(Clean):
    number: str = Field(min_length=1, max_length=50)
    order_date: dt.date
    due_date: dt.date | None = None  # blank: a week after the order date
    received_date: dt.date | None = None
    received_via: Literal["whatsapp", "email", "hand", "portal", "other"] | None = None
    project_id: str
    # each line has its own type now; an order-wide one still comes from devices with an older copy of the app
    category: Literal["dry", "wet", "ration", "vegetable"] | None = None
    company_id: str | None = None  # blank: Raghav Enterprises
    delivery_place: str | None = Field(None, max_length=200)
    remark: str | None = None
    attachment: str | None = Field(None, max_length=100)
    lines: list[DLineIn] = Field(min_length=1)


class SendIn(BaseModel):
    vendor_ids: list[str] | None = None  # blank: every vendor not sent yet or changed since


# ---- vendors, purchase rates and supply ----

def written_key(written: str) -> str:
    return " ".join(written.lower().split())[:300]


def learn_written(db: Session, written: str, item_id: str):
    """Remember how the jail writes an item, for the next order read."""
    key = written_key(written)
    m = db.scalar(select(OrderItemName).where(OrderItemName.written == key))
    if m:
        m.item_id = item_id
    else:
        db.add(OrderItemName(written=key, item_id=item_id))


def last_purchase(db: Session, item_ids) -> dict[str, tuple[Decimal, str | None]]:
    """Each item's latest purchase rate (GST extra) and vendor: from purchase bills, else from the DCs."""
    out: dict[str, tuple[Decimal, str | None]] = {}
    for item, rate, vendor in db.execute(
            select(PurchaseLine.item_id, PurchaseLine.rate, PurchaseBill.party_id)
            .join(PurchaseBill, PurchaseLine.bill_id == PurchaseBill.id)
            .where(PurchaseLine.item_id.in_(item_ids)).order_by(PurchaseBill.date)):
        out[item] = (rate, vendor)  # later bills overwrite earlier ones
    vendors = {name.lower(): id for id, name in names(db, Party).items()}
    from_dcs = {}
    for item, rate, supplier in db.execute(
            select(ChallanLine.item_id, ChallanLine.purchase_rate, ChallanLine.supplier)
            .join(Challan, ChallanLine.challan_id == Challan.id)
            .where(ChallanLine.item_id.in_(set(item_ids) - out.keys()), ChallanLine.purchase_rate.is_not(None))
            .order_by(Challan.date)):
        from_dcs[item] = (rate, vendors.get((supplier or "").strip().lower()))
    return out | from_dcs


def default_vendors(db: Session, item_ids) -> dict[str, str]:
    """The vendor each item is ordered from: the item's default vendor, else whoever supplied it last."""
    item_ids = set(item_ids)
    last = last_purchase(db, item_ids)
    out = {i: v for i, (_, v) in last.items() if v}
    for i in db.scalars(select(Item).where(Item.id.in_(item_ids), Item.default_vendor_id.is_not(None))):
        out[i.id] = i.default_vendor_id
    return out


def supplied(db: Session, orders: list[DemandOrder]) -> dict[tuple[str, str], Decimal]:
    """Quantity delivered against each order, by item: DCs of the same jail carrying the order's number."""
    keys = {(o.project_id, o.number): o.id for o in orders}
    out: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for project, number, item, qty in db.execute(
            select(Challan.project_id, Challan.order_no, ChallanLine.item_id, ChallanLine.delivered)
            .join(ChallanLine, ChallanLine.challan_id == Challan.id)
            .where(Challan.order_no.in_({o.number for o in orders}))):
        if (project, number) in keys:
            out[keys[project, number], item] += qty
    return out


def status(o: DemandOrder, sup: dict) -> str:
    wanted: dict[str | None, Decimal] = defaultdict(Decimal)
    for l in o.lines:
        wanted[l.item_id] += l.qty
    got = {i: sup.get((o.id, i), Decimal(0)) for i in wanted}
    if not any(got.values()):
        return "pending"
    return "completed" if all(i and got[i] >= q for i, q in wanted.items()) else "partial"


def qty_text(q: Decimal) -> str:
    return format(q.normalize(), "f")  # 10.000 -> "10", 2.500 -> "2.5"


def vendor_lines(o: DemandOrder, items: dict) -> dict[str, list[list[str]]]:
    """Each vendor's part of the order: [[item, qty, unit], ...], one row per item."""
    merged: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for l in o.lines:
        if l.vendor_id and l.item_id in items:
            merged[l.vendor_id][l.item_id] += l.qty
    return {v: [[items[i].name, qty_text(q), items[i].unit] for i, q in d.items()] for v, d in merged.items()}


def vendor_state(o: DemandOrder, lk: dict) -> list[dict]:
    """Per vendor: lines now, and whether they were emailed as they are (sent), never (not sent) or since changed."""
    now = vendor_lines(o, lk["items"])
    last = {e.vendor_id: e for e in o.emails}  # emails come oldest first
    out = []
    for v in now.keys() | last.keys():
        sent = last.get(v)
        sent_lines = json.loads(sent.lines) if sent and sent.kind != "cancel" else []
        lines = now.get(v, [])
        if not lines and not sent_lines:
            continue  # cancelled, and still nothing for them
        party = lk["vendors"].get(v)
        state = "not sent" if not sent else "sent" if sorted(sent_lines) == sorted(lines) else "changed"
        out.append({"vendor_id": v, "vendor": party and party.name, "email": party and party.email,
                    "file_name": pdf_name(o, lk["jails"][o.project_id], party.name if party else v),
                    "lines": len(lines), "state": state, "sent_at": sent and sent.sent_at,
                    "sent_kind": sent and sent.kind, "sent_to": sent and sent.to})
    return sorted(out, key=lambda s: s["vendor"] or "")


# ---- reading ----

def lookups(db: Session) -> dict:
    return {"items": {i.id: i for i in db.scalars(select(Item))}, "vendors": {p.id: p for p in db.scalars(select(Party))},
            "jails": {p.id: p for p in db.scalars(select(Project))}, "companies": names(db, Company)}


def summary(o: DemandOrder, lk: dict, sup: dict) -> dict:
    jail = lk["jails"].get(o.project_id)
    states = vendor_state(o, lk)
    return {**row(o), "jail": jail and jail.code, "company": lk["companies"].get(o.company_id),
            "line_count": len(o.lines), "unsure": sum(not l.sure for l in o.lines),
            "unmatched": sum(l.item_id is None for l in o.lines), "no_vendor": sum(l.vendor_id is None for l in o.lines),
            "status": status(o, sup), "vendor_count": len([s for s in states if s["lines"]]),
            "unsent": sum(s["state"] != "sent" for s in states), "file_name": pdf_name(o, jail, "All vendors")}


def detail(db: Session, o: DemandOrder) -> dict:
    lk = lookups(db)
    sup = supplied(db, [o])
    last = last_purchase(db, {l.item_id for l in o.lines if l.item_id})
    lines = []
    for l in o.lines:
        item = lk["items"].get(l.item_id)
        r = rate_on(db, item.id, o.order_date) if item else None
        rate, buy = r and r.rate, last.get(l.item_id, (None, None))[0]
        vendor = lk["vendors"].get(l.vendor_id)
        lines.append({**row(l), "item_name": item and item.name, "unit": item and item.unit, "rate": rate,
                      "purchase_rate": buy, "margin": round((rate - buy) / rate * 100, 1) if rate and buy is not None else None,
                      "vendor": vendor and vendor.name, "supplied": sup.get((o.id, l.item_id), Decimal(0))})
    jail = lk["jails"].get(o.project_id)
    return {**summary(o, lk, sup), "jail_name": jail and jail.name, "lines": lines, "vendors": vendor_state(o, lk),
            "emails": [{**row(e), "vendor": lk["vendors"][e.vendor_id].name if e.vendor_id in lk["vendors"] else None,
                        "lines": json.loads(e.lines)} for e in o.emails]}


def load_order(db: Session, id: str) -> DemandOrder:
    return load(db, DemandOrder, id, "order")


def orders_query(month: str | None, project_id: str | None, category: str | None = None):
    q = select(DemandOrder).options(selectinload(DemandOrder.lines), selectinload(DemandOrder.emails))
    if month:
        start, end = month_range(month)
        q = q.where(DemandOrder.order_date >= start, DemandOrder.order_date < end)
    if project_id:
        q = q.where(DemandOrder.project_id == project_id)
    if category:
        q = q.where(DemandOrder.category.in_((category, "mixed")))
    return q.order_by(DemandOrder.order_date.desc(), DemandOrder.number.desc())


@router.get("/ws/{ws}/demand-order-months")
def order_months(db: Session = Depends(ws_db)):
    return sorted({f"{d:%Y-%m}" for d in db.scalars(select(DemandOrder.order_date).distinct())}, reverse=True)


@router.get("/ws/{ws}/demand-orders")
def list_orders(month: str | None = Month, project_id: str | None = None, category: str | None = None,
                status_is: Literal["pending", "partial", "completed"] | None = None, db: Session = Depends(ws_db)):
    orders = list(db.scalars(orders_query(month, project_id, category)))
    lk, sup = lookups(db), supplied(db, orders)
    out = [summary(o, lk, sup) for o in orders]
    return [r for r in out if not status_is or r["status"] == status_is]


@router.get("/ws/{ws}/item-buying")
def item_buying(ids: list[str] = Query([]), db: Session = Depends(ws_db)):
    """For the order form: each item's latest purchase rate and the vendor it is ordered from."""
    last, vendors = last_purchase(db, ids), default_vendors(db, ids)
    return {i: {"purchase_rate": last[i][0] if i in last else None, "vendor_id": vendors.get(i)} for i in ids}


@router.get("/ws/{ws}/demand-orders/{id}")
def get_order(id: str, db: Session = Depends(ws_db)):
    return detail(db, load_order(db, id))


# ---- writing ----

def save_order(db: Session, o: DemandOrder | None, data: OrderIn) -> dict:
    cats = WS_CATEGORIES[db.info["workspace"]]
    if data.category and data.category not in cats:
        raise HTTPException(400, f"Orders here are {' or '.join(cats)}")
    jail = load(db, Project, data.project_id, "jail")
    company = load(db, Company, data.company_id, "company") if data.company_id else \
        by_name(db, Company, "Raghav Enterprises", "company")
    if db.scalar(select(DemandOrder.id).where(DemandOrder.project_id == jail.id, DemandOrder.number == data.number,
                                              DemandOrder.id != (o and o.id))):
        raise HTTPException(409, f"{jail.code} order {data.number} is already entered")
    items = ws_items(db)
    vendors = set(db.scalars(select(Party.id).where(Party.type == "vendor")))
    lines = []
    for n, l in enumerate(data.lines, 1):
        if l.item_id:
            ws_item(db, items, l.item_id, n)
        if not (l.item_id or l.written):
            raise HTTPException(400, f"Line {n}: pick an item")
        if l.vendor_id and l.vendor_id not in vendors:
            raise HTTPException(400, f"Line {n}: pick a vendor")
        item = items.get(l.item_id)
        cat = l.category or data.category or (item.category if item and item.category in cats else cats[0])
        if cat not in cats:
            raise HTTPException(400, f"Line {n}: items here are {' or '.join(cats)}")
        if l.item_id and l.written and l.sure:
            learn_written(db, l.written, l.item_id)
        lines.append(DemandLine(position=n, written=l.written, item_id=l.item_id, category=cat, qty=l.qty,
                                vendor_id=l.vendor_id, sure=l.sure or not l.item_id, remark=l.remark))
    for l in data.lines:
        if l.item_id and l.vendor_id:
            items[l.item_id].default_vendor_id = l.vendor_id  # the next order of this item pre-fills this vendor
    o = o or DemandOrder()
    for old in o.lines:
        db.delete(old)  # explicit, so each removed line is in the audit log
    for k in ("number", "order_date", "received_date", "received_via", "delivery_place", "remark", "attachment"):
        setattr(o, k, getattr(data, k))
    kinds = {l.category for l in lines}
    o.category = kinds.pop() if len(kinds) == 1 else "mixed"  # dry and wet on one order
    o.due_date = data.due_date or data.order_date + dt.timedelta(days=7)
    o.project_id, o.company_id, o.lines = jail.id, company.id, lines
    db.add(o)
    commit(db, "order")
    return detail(db, o)


@router.post("/ws/{ws}/demand-orders")
def add_order(data: OrderIn, db: Session = Depends(ws_db)):
    return save_order(db, None, data)


@router.put("/ws/{ws}/demand-orders/{id}")
def edit_order(id: str, data: OrderIn, db: Session = Depends(ws_db)):
    return save_order(db, load_order(db, id), data)


@router.delete("/ws/{ws}/demand-orders/{id}")
def remove_order(id: str, db: Session = Depends(ws_db)):
    db.delete(load_order(db, id))
    commit(db, "order")
    return {"ok": True}


# ---- the vendor's order: PDF and email ----

def latin(s) -> str:
    return str(s or "").encode("latin-1", "replace").decode("latin-1")  # the PDF's built-in font


def pdf_name(o: DemandOrder, jail: Project, vendor: str) -> str:
    """<date>_<jail>_<month-year>_<vendor>_<order no>"""
    name = f"{o.order_date:%d-%m-%Y}_{jail.code}_{o.order_date:%b-%Y}_{vendor}_{o.number}"
    return re.sub(r'[\\/:*?"<>|]', "-", name)


KIND_NOTE = {"correction": "CORRECTED ORDER: this replaces the order sent to you on {sent}.",
             "cancel": "CANCELLED: please do not supply the order sent to you on {sent}."}


def order_pdf(o: DemandOrder, lk: dict, parts: list[tuple[str, list, str | None, dt.datetime | None]]) -> bytes:
    """One page per vendor: (vendor id, [[item, qty, unit], ...], kind, when last sent)."""
    jail, company = lk["jails"][o.project_id], lk["companies"].get(o.company_id, "")
    pdf = FPDF()
    pdf.set_auto_page_break(True, 15)
    for vendor_id, lines, kind, sent in parts:
        vendor = lk["vendors"][vendor_id]
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 16)
        pdf.cell(0, 9, latin(company), align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, "PURCHASE ORDER", align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 5, latin(f"To: {vendor.name}" + (f"\n{vendor.address}" if vendor.address else "")),
                       new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        place = f"{jail.name} ({jail.code})" + (f", {o.delivery_place}" if o.delivery_place else "")
        for k, v in (("Order no", o.number), ("Order date", f"{o.order_date:%d-%m-%Y}"),
                     ("Deliver to", place), ("Deliver by", f"{o.due_date:%d-%m-%Y}" if o.due_date else "")):
            pdf.set_font("Helvetica", "B", 10)
            pdf.cell(25, 6, k + ":")
            pdf.set_font("Helvetica", "", 10)
            pdf.multi_cell(0, 6, latin(v), new_x="LMARGIN", new_y="NEXT")
        if kind in KIND_NOTE:
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 10)
            pdf.multi_cell(0, 6, KIND_NOTE[kind].format(sent=f"{sent:%d-%m-%Y}" if sent else "earlier"),
                           new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)
        pdf.set_font("Helvetica", "", 10)
        if lines:
            with pdf.table(col_widths=(10, 120, 30, 30), text_align=("CENTER", "LEFT", "RIGHT", "LEFT")) as table:
                table.row(["#", "ITEM", "QTY", "UNIT"])
                for n, (name, q, unit) in enumerate(lines, 1):
                    table.row([str(n), latin(name), q, latin(unit)])
        pdf.ln(12)
        pdf.cell(0, 6, latin(f"For {company}"), align="R", new_x="LMARGIN", new_y="NEXT")
        pdf.cell(0, 6, "Authorised signatory", align="R")
    return bytes(pdf.output())


def pdf_response(content: bytes, name: str) -> Response:
    return Response(content, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{latin(name)}.pdf"'})


@router.get("/ws/{ws}/demand-orders/{id}/pdf")
def get_pdf(id: str, vendor_id: str | None = None, db: Session = Depends(ws_db)):
    """One vendor's order, or every vendor's (a page each) to print."""
    o, lk = load_order(db, id), lookups(db)
    now = vendor_lines(o, lk["items"])
    picked = [vendor_id] if vendor_id else sorted(now, key=lambda v: lk["vendors"][v].name)
    if not picked or any(v not in now for v in picked):
        raise HTTPException(404, "No vendor has items on this order yet")
    name = pdf_name(o, lk["jails"][o.project_id], lk["vendors"][vendor_id].name if vendor_id else "All vendors")
    return pdf_response(order_pdf(o, lk, [(v, now[v], None, None) for v in picked]), name)


def email_for(o: DemandOrder, lk: dict, vendor: Party, lines: list, kind: str, sent: dt.datetime | None,
              sender: str, pdf: bytes, name: str) -> EmailMessage:
    jail, company = lk["jails"][o.project_id], lk["companies"].get(o.company_id, "")
    due = f"{o.due_date:%d-%m-%Y}" if o.due_date else "as soon as possible"
    place = f"{jail.name} ({jail.code})" + (f", {o.delivery_place}" if o.delivery_place else "")
    when = f"{sent:%d-%m-%Y}" if sent else "earlier"
    head = {"order": f"Please supply the following to {place} by {due}.",
            "correction": f"This corrects our order sent to you on {when}; please follow this one. "
                          f"Supply the following to {place} by {due}.",
            "cancel": f"Please cancel our order sent to you on {when}: nothing from it is needed from you now."}[kind]
    rows = "\n".join(f"{n}. {item} - {q} {unit}" for n, (item, q, unit) in enumerate(lines, 1))
    msg = EmailMessage()
    msg["Subject"] = f"{ {'order': 'Order', 'correction': 'Corrected order', 'cancel': 'Cancelled order'}[kind] } " \
                     f"{o.number} - {jail.code}" + (f", deliver by {due}" if kind != "cancel" else "")
    msg["From"], msg["To"] = formataddr((company, sender)), vendor.email
    msg.set_content(f"Dear {vendor.name},\n\n{head}\nOrder no: {o.number} dated {o.order_date:%d-%m-%Y}\n\n"
                    + (f"{rows}\n\nThe order is attached as a PDF.\n\n" if rows else "")
                    + f"Regards,\n{company}\n")
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=f"{name}.pdf")
    return msg


@router.post("/ws/{ws}/demand-orders/{id}/send")
def send_order(id: str, data: SendIn, db: Session = Depends(ws_db)):
    o, lk = load_order(db, id), lookups(db)
    states = {s["vendor_id"]: s for s in vendor_state(o, lk)}
    picked = data.vendor_ids or [v for v, s in states.items() if s["state"] != "sent"]
    if not picked:
        raise HTTPException(400, "Every vendor already has this order as it is")
    if any(v not in states for v in picked):
        raise HTTPException(400, "That vendor has nothing on this order")
    missing = [states[v]["vendor"] for v in picked if not states[v]["email"]]
    if missing:
        raise HTTPException(400, f"Add an email for {', '.join(missing)} under Parties")
    unsure = [str(l.position) for l in o.lines if l.vendor_id in picked and (not l.sure or not l.item_id)]
    if unsure:
        raise HTTPException(400, f"Check the item on line {', '.join(unsure)} first (orange or blank)")
    now = vendor_lines(o, lk["items"])
    sender, server = smtp(db)
    sent = []
    try:
        for v in picked:
            s, lines, vendor = states[v], now.get(v, []), lk["vendors"][v]
            kind = "cancel" if not lines else "order" if s["sent_kind"] in (None, "cancel") else \
                "correction" if s["state"] == "changed" else "order"
            name = pdf_name(o, lk["jails"][o.project_id], vendor.name)
            pdf = order_pdf(o, lk, [(v, lines, kind, s["sent_at"])])
            try:
                server.send_message(email_for(o, lk, vendor, lines, kind, s["sent_at"], sender, pdf, name))
            except smtplib.SMTPException as e:
                raise HTTPException(502, f"Gmail did not send {vendor.name}'s order: {e}"
                                         + (f" (sent to {', '.join(sent)})" if sent else "")) from None
            db.add(OrderEmail(order_id=o.id, vendor_id=v, to=vendor.email, kind=kind, lines=json.dumps(lines)))
            db.commit()  # each one as it goes, so a later failure keeps the record of what went
            sent.append(vendor.name)
    finally:
        quit_quietly(server)
    db.refresh(o)
    return {**detail(db, o), "sent": sent}


@router.get("/ws/{ws}/demand-orders-export")
def export_orders(month: str | None = Month, project_id: str | None = None, category: str | None = None,
                  db: Session = Depends(ws_db)):
    orders = list(db.scalars(orders_query(month, project_id, category)))
    lk, sup = lookups(db), supplied(db, orders)
    rows = []
    for o in reversed(orders):
        jail, st = lk["jails"].get(o.project_id), status(o, sup)
        for l in o.lines:
            if category and l.category != category:
                continue
            item, vendor = lk["items"].get(l.item_id), lk["vendors"].get(l.vendor_id)
            rows.append([f"{o.order_date:%d-%m-%Y}", o.number, jail and jail.code, l.category, item and item.name,
                         l.written, float(l.qty), item and item.unit, vendor and vendor.name,
                         float(sup.get((o.id, l.item_id), 0)), st])
    return xlsx_response(f"Demand orders {month or 'all'}.xlsx",
                         ["Date", "Order no", "Jail", "Category", "Item", "As written", "Qty", "Unit", "Vendor",
                          "Supplied", "Status"], rows)
