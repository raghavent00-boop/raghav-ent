"""Phase 3: funds (Raghav's bank, Rama's bank, petty cash) and every movement of money in or out
of them: vendor payments, expenses (transport included), receipts and transfers between funds.
Global like the payment sheets, which cover all workspaces; an entry may name its workspace."""
import datetime as dt
import mimetypes
import re
import uuid
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from .auth import current_user, get_db
from .challans import Month, month_range, names
from .db import WORKSPACES, workspace_session
from .excel import xlsx_response
from .masters import Clean, IfMatch, RecordId, check_unique, check_version, commit, load, row, snapshot, version
from .models import (DELIVERY_TYPES, EXPENSE_TYPES, Attachment, Company, Entry, Fund, Party, Project, PurchaseBill, PurchaseDoc)
from .purchases import bill_total, doc_total
from .sales import PAYMENT_IN

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])
WS = Literal["canteen", "gat1", "gat2"]


class FundIn(Clean):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["bank", "cash"]
    company_id: str | None = None
    opening_balance: Decimal = Decimal(0)
    opening_date: dt.date | None = None
    active: bool = True


class EntryIn(Clean):
    date: dt.date
    kind: Literal["payment", "expense", "receipt", "transfer"]
    fund_id: str
    to_fund_id: str | None = None  # transfer: where the money goes
    amount: Decimal = Field(ge=0)
    party_id: str | None = None
    name: str | None = Field(None, max_length=150)
    mode: str | None = Field(None, max_length=20)
    ref_no: str | None = Field(None, max_length=60)
    against: str | None = Field(None, max_length=200)
    bill_no: str | None = Field(None, max_length=50)
    bill_date: dt.date | None = None
    workspace: WS | None = None
    bill_id: str | None = None
    project_id: str | None = None
    challan_no: int | None = Field(None, ge=1)
    expense_type: Literal[EXPENSE_TYPES] | None = None
    ordered_by: str | None = Field(None, max_length=80)
    given_by: str | None = Field(None, max_length=80)
    delivery_type: Literal[DELIVERY_TYPES] | None = None
    items: str | None = Field(None, max_length=200)
    qty: str | None = Field(None, max_length=50)
    time: str | None = Field(None, max_length=10)
    remark: str | None = None
    attachment: str | None = Field(None, max_length=100)


# ---- balances ----

def signed(e: Entry, fund_id: str) -> Decimal:
    """What an entry does to one fund's balance."""
    into = (e.kind == "receipt" and e.fund_id == fund_id) or e.to_fund_id == fund_id
    return e.amount if into else -e.amount


def balances(db: Session, until: dt.date | None = None) -> dict[str, Decimal]:
    """Each fund's balance at the end of `until` (default: everything entered)."""
    bal = {f.id: f.opening_balance for f in db.scalars(select(Fund))}
    q = select(Entry) if until is None else select(Entry).where(Entry.date <= until)
    for e in db.scalars(q):
        bal[e.fund_id] += signed(e, e.fund_id)
        if e.to_fund_id:
            bal[e.to_fund_id] += e.amount
    return bal


def fund_out(f: Fund, bal: dict, companies: dict) -> dict:
    return {**row(f), "company": companies.get(f.company_id), "balance": bal.get(f.id, f.opening_balance)}


# ---- funds ----

@router.get("/funds")
def list_funds(db: Session = Depends(get_db)):
    bal, companies = balances(db), names(db, Company)
    return [fund_out(f, bal, companies) for f in db.scalars(select(Fund).order_by(Fund.kind, Fund.name))]


def save_fund(db: Session, f: Fund | None, data: FundIn) -> dict:
    values = data.to_db()
    check_unique(db, Fund, values, "fund", own_id=f and f.id)
    if values["company_id"]:
        load(db, Company, values["company_id"], "company")
    f = f or Fund()
    for k, v in values.items():
        setattr(f, k, v)
    db.add(f)
    commit(db, "fund")
    return fund_out(f, balances(db), names(db, Company))


@router.post("/funds")
def add_fund(data: FundIn, db: Session = Depends(get_db)):
    return save_fund(db, None, data)


@router.put("/funds/{id}")
def edit_fund(id: str, data: FundIn, db: Session = Depends(get_db)):
    return save_fund(db, load(db, Fund, id, "fund"), data)


@router.delete("/funds/{id}")
def remove_fund(id: str, db: Session = Depends(get_db)):
    db.delete(load(db, Fund, id, "fund"))
    commit(db, "fund")  # refused while entries use it
    return {"ok": True}


# ---- entries ----

def lookups(db: Session) -> dict:
    return {"funds": names(db, Fund), "parties": names(db, Party), "jails": names(db, Project, "code")}


def entry_out(e: Entry, lk: dict) -> dict:
    return {**row(e), "fund": lk["funds"].get(e.fund_id), "to_fund": lk["funds"].get(e.to_fund_id),
            "party": lk["parties"].get(e.party_id), "jail": lk["jails"].get(e.project_id), "version": version(snapshot(e))}


@router.get("/entry-months")
def entry_months(db: Session = Depends(get_db)):
    return sorted({f"{d:%Y-%m}" for d in db.scalars(select(Entry.date).distinct())}, reverse=True)


def find_entries(db: Session, fund_id=None, kind=None, month=None, workspace=None, party_id=None, expense_type=None):
    q = select(Entry)
    if fund_id:
        q = q.where(or_(Entry.fund_id == fund_id, Entry.to_fund_id == fund_id))
    if month:
        start, end = month_range(month)
        q = q.where(Entry.date >= start, Entry.date < end)
    for col, val in ((Entry.kind, kind), (Entry.workspace, workspace), (Entry.party_id, party_id),
                     (Entry.expense_type, expense_type)):
        if val:
            q = q.where(col == val)
    return db.scalars(q.order_by(Entry.date, Entry.created_at, Entry.id)).all()


@router.get("/entries")
def list_entries(fund_id: str | None = None, kind: str | None = None, month: str | None = Month,
                 workspace: str | None = None, party_id: str | None = None, expense_type: str | None = None,
                 db: Session = Depends(get_db)):
    """With fund_id: that fund's ledger, each row with the running balance, like a payment sheet."""
    rows = find_entries(db, fund_id, kind, month, workspace, party_id, expense_type)
    lk = lookups(db)
    out = [entry_out(e, lk) for e in rows]
    opening = closing = None
    if fund_id:
        f = load(db, Fund, fund_id, "fund")
        opening = f.opening_balance
        if month:
            before = month_range(month)[0] - dt.timedelta(days=1)
            opening = balances(db, before)[fund_id]
        closing = opening
        for e, o in zip(rows, out):
            o["signed"] = signed(e, fund_id)
            closing = o["balance"] = closing + o["signed"]
    return {"entries": out, "opening": opening, "closing": closing}


def save_entry(db: Session, e: Entry | None, data: EntryIn) -> dict:
    v = data.to_db()
    funds = set(db.scalars(select(Fund.id)))
    if v["fund_id"] not in funds:
        raise HTTPException(400, "Pick the fund")
    if v["kind"] != "transfer":
        v["to_fund_id"] = None
    elif v["to_fund_id"] not in funds or v["to_fund_id"] == v["fund_id"]:
        raise HTTPException(400, "Pick another fund for the money to go to")
    if v["kind"] == "expense":
        v["expense_type"] = v["expense_type"] or "other"
    else:
        v["expense_type"] = None
    if v["bill_id"]:
        if not v["workspace"]:
            raise HTTPException(400, "Pick the workspace the bill is in")
        with workspace_session(v["workspace"]) as w:
            bill = w.get(PurchaseBill, v["bill_id"])
        if not bill:
            raise HTTPException(400, "That bill no longer exists")
        if v["party_id"] and v["party_id"] != bill.party_id:
            raise HTTPException(400, "That bill is from another vendor")
        v.update(party_id=bill.party_id, bill_no=v["bill_no"] or bill.bill_no, bill_date=v["bill_date"] or bill.date)
    if v["party_id"]:
        v["name"] = v["name"] or load(db, Party, v["party_id"], "party").name
    if v["project_id"]:
        load(db, Project, v["project_id"], "jail")
    if not v["name"] and v["kind"] in ("payment", "receipt"):
        raise HTTPException(400, "Say who was paid" if v["kind"] == "payment" else "Say who the money came from")
    e = e or Entry()
    for k, val in v.items():
        setattr(e, k, val)
    db.add(e)
    commit(db, "entry")
    return entry_out(e, lookups(db))


@router.post("/entries")
def add_entry(data: EntryIn, db: Session = Depends(get_db), rid: str | None = RecordId):
    if rid and (e := db.get(Entry, rid)):
        return entry_out(e, lookups(db))  # sent again from a device's outbox: the first one stands
    return save_entry(db, Entry(id=rid) if rid else None, data)


def own_entry(db: Session, id: str) -> Entry:
    e = load(db, Entry, id, "entry")
    if e.source == PAYMENT_IN:
        raise HTTPException(409, f"This receipt is from Payment-In ({e.workspace}): change it there")
    return e


@router.put("/entries/{id}")
def edit_entry(id: str, data: EntryIn, db: Session = Depends(get_db), if_match: str | None = IfMatch):
    e = own_entry(db, id)
    check_version(if_match, snapshot(e))
    return save_entry(db, e, data)


@router.delete("/entries/{id}")
def remove_entry(id: str, db: Session = Depends(get_db)):
    db.delete(own_entry(db, id))
    commit(db, "entry")
    return {"ok": True}


@router.get("/entries-export")
def export_entries(fund_id: str | None = None, kind: str | None = None, month: str | None = Month,
                   workspace: str | None = None, party_id: str | None = None, expense_type: str | None = None,
                   db: Session = Depends(get_db)):
    data = list_entries(fund_id, kind, month, workspace, party_id, expense_type, db)
    heads = ["Date", "Kind", "Fund", "To fund", "Paid to / from", "Amount", "Mode", "UTR / ref", "Against",
             "Bill no", "Bill date", "Type", "Ordered by", "Given by", "Workspace", "Jail", "DC no",
             "Delivery", "Items", "Qty", "Time", "Remark"]
    if fund_id:
        heads[5:6] = ["In", "Out", "Balance"]
    rows = []
    for e in data["entries"]:
        amount = ([e["signed"] if e["signed"] > 0 else None, -e["signed"] if e["signed"] < 0 else None, e["balance"]]
                  if fund_id else [e["amount"]])
        rows.append([e["date"], e["kind"], e["fund"], e["to_fund"], e["name"], *amount, e["mode"], e["ref_no"],
                     e["against"], e["bill_no"], e["bill_date"], e["expense_type"], e["ordered_by"], e["given_by"],
                     e["workspace"], e["jail"], e["challan_no"], e["delivery_type"], e["items"], e["qty"], e["time"],
                     e["remark"]])
    if fund_id:
        rows.insert(0, [None, None, None, None, "Opening balance", None, None, data["opening"]])
    name = {"payment": "Payments", "expense": "Expenses", "receipt": "Receipts", "transfer": "Transfers"}.get(kind, "Payment sheet")
    return xlsx_response(f"{name} {month or 'all'}.xlsx", heads, rows)


# ---- pending vendor payments ----

@router.get("/pending-payments")
def pending_payments(db: Session = Depends(get_db)):
    """What each vendor is still owed: opening balance + bills - returns (all workspaces) - payments."""
    billed: dict[str, Decimal] = defaultdict(Decimal)
    returned: dict[str, Decimal] = defaultdict(Decimal)
    for ws in WORKSPACES:
        with workspace_session(ws) as w:
            for b in w.scalars(select(PurchaseBill).options(selectinload(PurchaseBill.lines))):
                billed[b.party_id] += bill_total(b)
            for d in w.scalars(select(PurchaseDoc).options(selectinload(PurchaseDoc.lines))
                               .where(PurchaseDoc.kind == "return")):
                returned[d.party_id] += doc_total(d)
    paid: dict[str, Decimal] = defaultdict(Decimal)
    for e in db.scalars(select(Entry).where(Entry.kind == "payment", Entry.party_id.is_not(None))):
        paid[e.party_id] += e.amount
    out = []
    for p in db.scalars(select(Party).where(Party.type == "vendor").order_by(Party.name)):
        opening = -p.opening_balance  # a party's opening balance is + when they owe you
        if opening or billed[p.id] or returned[p.id] or paid[p.id]:
            out.append({"party_id": p.id, "name": p.name, "opening": opening, "billed": billed[p.id],
                        "returned": returned[p.id], "paid": paid[p.id],
                        "pending": opening + billed[p.id] - returned[p.id] - paid[p.id]})
    out.sort(key=lambda r: -r["pending"])
    return {"vendors": out, "total": sum((r["pending"] for r in out), Decimal(0))}


# ---- attachments: a bill's or an expense's photo or PDF ----

KINDS_OK = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".pdf"}
NAME = r"^[0-9a-f]{32}\.[a-z]+$"


def attachment(db: Session, name: str) -> bytes:
    a = db.get(Attachment, name) if re.fullmatch(NAME, name) else None
    if not a:
        raise HTTPException(404, "That file is gone: attach it again")
    return a.content


@router.post("/attachments")
def upload_attachment(file: UploadFile = File(...), db: Session = Depends(get_db)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in KINDS_OK:
        raise HTTPException(400, "Attach a photo (JPG, PNG) or a PDF")
    content = file.file.read(10 * 1024 * 1024 + 1)
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, "The file is over 10 MB")
    name = uuid.uuid4().hex + ext
    db.add(Attachment(name=name, content=content))
    db.commit()
    return {"name": name}


@router.get("/attachments/{name}")
def get_attachment(name: str = PathParam(pattern=NAME), db: Session = Depends(get_db)):
    return Response(attachment(db, name), media_type=mimetypes.guess_type(name)[0] or "application/octet-stream")
