"""Phase 2: delivery challans (DCs) and CC, kept per workspace (canteen, gat1, gat2).

A DC stores what was delivered, accepted and finally billed. Its printed challans are worked out
when asked for, so a changed quantity re-splits them: one full-value challan of the billing party
(NCCF) plus the company's challans, each at most Rs 99,997 with GST."""
import datetime as dt
import re
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from .auth import current_user
from .db import workspace_session
from .excel import xlsx_response
from .masters import Clean, IfMatch, RecordId, check_version, commit, load, rate_on, row, snapshot, version
from .models import WS_CATEGORIES, CCSettlement, Challan, ChallanLine, Company, Item, Party, Project, User

router = APIRouter(prefix="/api/ws/{ws}")

LIMIT = Decimal("99997")  # most a company may bill on one challan, GST included
MEASURED = {"KG", "LTR", "LT", "L", "GM", "G", "ML"}  # cut to 3 decimals; other units in whole numbers
Month = Query(None, pattern=r"^\d{4}-\d{2}$")
Basis = Literal["delivered", "final"]


def ws_db(ws: Literal["canteen", "gat1", "gat2"], user: User = Depends(current_user)):
    with workspace_session(ws) as db:
        db.info["user_id"] = user.id
        yield db


# ---- shapes ----

class LineIn(Clean):
    id: str | None = None
    item_id: str
    category: Literal["dry", "wet", "ration", "vegetable"] | None = None  # blank: the DC's, else the item's
    delivered: Decimal = Field(ge=0)
    accepted: Decimal | None = Field(None, ge=0)  # blank: all accepted
    final: Decimal | None = Field(None, ge=0)  # blank: accepted counts
    rate: Decimal | None = Field(None, ge=0)  # blank: the item's rate on the DC date
    gst_rate: Decimal | None = Field(None, ge=0, le=100)  # blank: the item's
    purchase_rate: Decimal | None = Field(None, ge=0)
    cc_qty: Decimal | None = None  # blank: delivered - accepted
    supplier: str | None = Field(None, max_length=150)
    supplier_invoice: str | None = Field(None, max_length=50)
    demanded_item: str | None = Field(None, max_length=200)
    demanded_qty: Decimal | None = Field(None, ge=0)
    adjusted: Decimal | None = None
    remark: str | None = None


class ChallanIn(Clean):
    number: int | None = Field(None, ge=1)  # blank: the next number
    date: dt.date
    order_date: dt.date | None = None
    order_no: str | None = Field(None, max_length=50)
    project_id: str
    # each line has its own type now; a DC-wide one still comes from devices with an older copy of the app
    category: Literal["dry", "wet", "ration", "vegetable"] | None = None
    company_id: str | None = None  # blank: Raghav Enterprises
    billing_id: str | None = None  # blank: NCCF
    remark: str | None = None
    lines: list[LineIn] = Field(min_length=1)


class CCIn(BaseModel):
    cc_qty: Decimal | None  # null: back to delivered - accepted


class SettlementIn(Clean):
    date: dt.date
    project_id: str
    amount: Decimal
    remark: str | None = None


# ---- quantities, values and the challan split ----

def final_qty(line: ChallanLine) -> Decimal:
    return line.accepted if line.final is None else line.final


def cc_of(line: ChallanLine) -> Decimal:
    return line.delivered - line.accepted if line.cc_qty is None else line.cc_qty


def basis_qty(line: ChallanLine, basis: str) -> Decimal:
    return line.delivered if basis == "delivered" else final_qty(line)


def money(x) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"), ROUND_HALF_UP)


def line_value(qty, rate, gst_rate) -> tuple[Decimal, Decimal]:
    """(taxable, GST) of one challan line, each rounded to paise."""
    taxable = money(qty * rate)
    return taxable, money(taxable * gst_rate / 100)


def step_for(unit: str) -> Decimal:
    return Decimal("0.001") if unit.upper() in MEASURED else Decimal(1)


def split(lines, limit: Decimal = LIMIT) -> list[list[tuple]]:
    """Fill challans in line order, each at most `limit` with GST; a line that does not fit is
    cut by quantity and goes on in the next challan. lines: (key, qty, rate, gst_rate, step).
    Returns the challans as lists of (key, qty)."""
    parts, part, room = [], [], limit
    for key, qty, rate, gst, step in lines:
        unit_price = rate * (1 + gst / 100)
        while qty > 0:
            take = qty if not unit_price else min(qty, (room / unit_price).quantize(step, ROUND_DOWN))
            while take > 0 and sum(line_value(take, rate, gst)) > room:  # paise rounding
                take -= step
            if take <= 0:
                if not part:
                    raise HTTPException(400, f"One unit at Rs {rate} + GST is more than Rs {limit}")
                parts.append(part)
                part, room = [], limit
                continue
            part.append((key, take))
            room -= sum(line_value(take, rate, gst))
            qty -= take
    if part:
        parts.append(part)
    return parts


def file_name(number: str, day: dt.date, vendor: str, order_no: str | None) -> str:
    """DC<number>_<MM-YY>_<vendor>_<order no>; '/' in MM/YY is not allowed in file names."""
    name = f"{number}_{day:%m-%y}_{vendor}_{order_no or ''}".rstrip("_")
    return re.sub(r'[\\/:*?"<>|]', "-", name)


def documents(db: Session, c: Challan, basis: str) -> list[dict]:
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_({l.item_id for l in c.lines})))}
    picked = [(l, basis_qty(l, basis)) for l in c.lines]
    picked = [(l, q) for l, q in picked if q > 0]
    company, billing = db.get(Company, c.company_id), db.get(Party, c.billing_id)

    def doc(kind: str, number: str, vendor, picks) -> dict:
        lines = []
        for l, q in picks:
            item = items[l.item_id]
            taxable, gst = line_value(q, l.rate, l.gst_rate)
            lines.append({"item": item.name, "hsn": item.hsn, "unit": item.unit, "qty": q, "rate": l.rate,
                          "gst_rate": l.gst_rate, "taxable": taxable, "gst": gst, "total": taxable + gst,
                          "remark": l.remark})
        taxable, gst = sum(x["taxable"] for x in lines), sum(x["gst"] for x in lines)
        name = vendor.name if vendor else ""
        return {"kind": kind, "number": number, "vendor": name, "vendor_address": getattr(vendor, "address", None),
                "file_name": file_name(number, c.date, name, c.order_no),
                "lines": lines, "taxable": taxable, "gst": gst, "total": taxable + gst}

    parts = split([(l, q, l.rate, l.gst_rate, step_for(items[l.item_id].unit)) for l, q in picked])
    return [doc("billing", f"DC{c.number}", billing, picked)] + [
        doc("company", f"DC{c.number}-{n}", company, part) for n, part in enumerate(parts, 1)
    ]


# ---- reading ----

def month_range(month: str) -> tuple[dt.date, dt.date]:
    y, m = map(int, month.split("-"))
    return dt.date(y, m, 1), dt.date(y + m // 12, m % 12 + 1, 1)


def filtered(q, month: str | None, project_id: str | None, category: str | None = None):
    if month:
        start, end = month_range(month)
        q = q.where(Challan.date >= start, Challan.date < end)
    if project_id:
        q = q.where(Challan.project_id == project_id)
    if category:
        q = q.where(Challan.category.in_((category, "mixed")))
    return q


def names(db: Session, model, attr: str = "name") -> dict:
    return {o.id: getattr(o, attr) for o in db.scalars(select(model))}


def summary(c: Challan, jails: dict, companies: dict) -> dict:
    value = lambda qty: money(sum(qty(l) * l.rate for l in c.lines))  # noqa: E731
    return {**row(c), "jail": jails.get(c.project_id), "company": companies.get(c.company_id),
            "line_count": len(c.lines), "delivered_value": value(lambda l: l.delivered),
            "accepted_value": value(lambda l: l.accepted), "final_value": value(final_qty), "cc_value": value(cc_of)}


def load_challan(db: Session, id: str) -> Challan:
    return load(db, Challan, id, "challan")


@router.get("/challan-months")
def challan_months(db: Session = Depends(ws_db)):
    """Months that have challans, newest first, e.g. ["2026-11", "2026-10"]."""
    return sorted({f"{d:%Y-%m}" for d in db.scalars(select(Challan.date).distinct())}, reverse=True)


@router.get("/challans")
def list_challans(month: str | None = Month, project_id: str | None = None, category: str | None = None,
                  db: Session = Depends(ws_db)):
    q = filtered(select(Challan).options(selectinload(Challan.lines)), month, project_id, category)
    jails, companies = names(db, Project, "code"), names(db, Company)
    return [summary(c, jails, companies) for c in db.scalars(q.order_by(Challan.date.desc(), Challan.number.desc()))]


@router.get("/challans/{id}")
def get_challan(id: str, db: Session = Depends(ws_db)):
    c = load_challan(db, id)
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_({l.item_id for l in c.lines})))}
    lines = [{**row(l), "item_name": items[l.item_id].name, "unit": items[l.item_id].unit,
              "hsn": items[l.item_id].hsn, "final_qty": final_qty(l), "cc": cc_of(l)} for l in c.lines]
    out = summary(c, names(db, Project, "code"), names(db, Company))
    out["billing"] = (b := db.get(Party, c.billing_id)) and b.name
    out["challan_count"] = {b: len(documents(db, c, b)) for b in ("delivered", "final")}
    return {**out, "lines": lines, "version": version(snapshot(c, c.lines))}


@router.get("/challans/{id}/documents")
def challan_documents(id: str, basis: Basis = "final", db: Session = Depends(ws_db)):
    """Everything a print needs: the DC header, its jail, and each challan with its lines."""
    c = load_challan(db, id)
    jail = db.get(Project, c.project_id)
    return {"challan": {**row(c), "jail": jail and jail.name, "jail_address": jail and jail.address},
            "documents": documents(db, c, basis)}


@router.get("/challans/{id}/excel")
def challan_excel(id: str, basis: Basis = "final", doc: int = Query(0, ge=0), db: Session = Depends(ws_db)):
    docs = documents(db, load_challan(db, id), basis)
    if doc >= len(docs):
        raise HTTPException(404, "That challan no longer exists")
    d = docs[doc]
    if d["kind"] == "billing":  # like NCCF's printed challan: no prices
        return xlsx_response(f"{d['file_name']}.xlsx", ["SR NO", "ITEM NAME", "QTY", "REMARK"],
                             [[n, x["item"], x["qty"], x["remark"]] for n, x in enumerate(d["lines"], 1)])
    rows = [[n, x["item"], x["hsn"], x["unit"], x["qty"], x["rate"], x["taxable"], x["gst_rate"], x["gst"], x["total"]]
            for n, x in enumerate(d["lines"], 1)]
    rows.append([None, "TOTAL", None, None, None, None, d["taxable"], None, d["gst"], d["total"]])
    return xlsx_response(f"{d['file_name']}.xlsx",
                         ["#", "Item", "HSN", "Unit", "Qty", "Rate", "Taxable", "GST %", "GST", "Total"], rows)


@router.get("/challans-export")
def export_challans(month: str | None = Month, project_id: str | None = None, category: str | None = None,
                    db: Session = Depends(ws_db)):
    q = filtered(select(Challan).options(selectinload(Challan.lines)), month, project_id, category)
    jails, items = names(db, Project, "code"), names(db, Item)
    rows = [[c.number, c.date, jails.get(c.project_id), l.category, c.order_no, items.get(l.item_id), l.delivered,
             l.accepted, l.final, l.rate, l.gst_rate, money(l.delivered * l.rate), money(final_qty(l) * l.rate),
             cc_of(l), money(cc_of(l) * l.rate), l.purchase_rate, l.supplier, l.remark]
            for c in db.scalars(q.order_by(Challan.date, Challan.number)) for l in c.lines
            if not category or l.category == category]
    return xlsx_response(f"Challans {month or 'all'}.xlsx",
                         ["DC no", "Date", "Jail", "Type", "Order no", "Item", "Delivered", "Accepted", "Final", "Rate",
                          "GST %", "Delivered value", "Final value", "CC qty", "CC value", "Purchase rate", "Supplier",
                          "Remark"], rows)


# ---- writing ----

def by_name(db: Session, model, name: str, what: str):
    obj = db.scalar(select(model).where(model.name == name))
    if not obj:
        raise HTTPException(400, f"Pick the {what}")
    return obj


def save_challan(db: Session, c: Challan, data: ChallanIn) -> dict:
    ws = db.info["workspace"]
    cats = WS_CATEGORIES[ws]
    if data.category and data.category not in cats:
        raise HTTPException(400, f"Challans here are {' or '.join(cats)}")
    jail = load(db, Project, data.project_id, "jail")
    if ws not in jail.workspaces.split(","):
        raise HTTPException(400, f"{jail.name} does not order in this workspace")
    company = load(db, Company, data.company_id, "company") if data.company_id else \
        by_name(db, Company, "Raghav Enterprises", "company")
    billing = load(db, Party, data.billing_id, "billing party") if data.billing_id else \
        by_name(db, Party, "NCCF", "billing party")
    number = data.number or c.number or (max(db.scalars(select(Challan.number)), default=0) + 1)
    if db.scalar(select(Challan.id).where(Challan.number == number, Challan.id != c.id)):
        raise HTTPException(409, f"DC {number} already exists")

    header = data.model_dump(exclude={"lines", "category"})  # the DC's type comes from its lines, below
    header.update(number=number, company_id=company.id, billing_id=billing.id)
    for k, v in header.items():
        setattr(c, k, v)
    old = {l.id: l for l in c.lines}
    lines = []
    for pos, ln in enumerate(data.lines, 1):
        item = load(db, Item, ln.item_id, "item")
        rate = ln.rate
        if rate is None:
            r = rate_on(db, item.id, data.date)
            if not r:
                raise HTTPException(400, f"{item.name} has no rate on {data.date:%d/%m/%Y}; enter one")
            rate = r.rate
        cat = ln.category or data.category or (item.category if item.category in cats else cats[0])
        if cat not in cats:
            raise HTTPException(400, f"{item.name}: items here are {' or '.join(cats)}")
        line = old.get(ln.id) or ChallanLine()
        values = ln.model_dump(exclude={"id"})
        values.update(position=pos, rate=rate, category=cat,
                      accepted=ln.delivered if ln.accepted is None else ln.accepted,
                      gst_rate=item.gst_rate if ln.gst_rate is None else ln.gst_rate)
        for k, v in values.items():
            setattr(line, k, v)
        lines.append(line)
    for gone in set(old) - {l.id for l in lines}:
        db.delete(old[gone])  # explicit, so the audit log sees it (orphan removal would not)
    c.lines = lines
    kinds = {l.category for l in lines}
    c.category = kinds.pop() if len(kinds) == 1 else "mixed"  # dry and wet on one DC
    db.add(c)
    commit(db, "challan")
    return get_challan(c.id, db)


@router.post("/challans")
def add_challan(data: ChallanIn, db: Session = Depends(ws_db), rid: str | None = RecordId):
    if rid and db.get(Challan, rid):
        return get_challan(rid, db)  # sent again from a device's outbox: the first one stands
    return save_challan(db, Challan(id=rid) if rid else Challan(), data)


@router.put("/challans/{id}")
def edit_challan(id: str, data: ChallanIn, db: Session = Depends(ws_db), if_match: str | None = IfMatch):
    c = load_challan(db, id)
    check_version(if_match, snapshot(c, c.lines))
    return save_challan(db, c, data)


@router.delete("/challans/{id}")
def remove_challan(id: str, db: Session = Depends(ws_db)):
    db.delete(load_challan(db, id))
    commit(db, "challan")
    return {"ok": True}


# ---- CC: delivered minus accepted, settled by hand ----

def cc_lines(db: Session, month: str | None, project_id: str | None):
    q = select(ChallanLine, Challan).join(Challan).where(
        or_(ChallanLine.cc_qty.is_not(None), ChallanLine.delivered != ChallanLine.accepted))
    return db.execute(filtered(q, month, project_id).order_by(Challan.date, Challan.number, ChallanLine.position)).all()


def settlements(db: Session, month: str | None, project_id: str | None):
    q = select(CCSettlement).order_by(CCSettlement.date)
    if month:
        start, end = month_range(month)
        q = q.where(CCSettlement.date >= start, CCSettlement.date < end)
    if project_id:
        q = q.where(CCSettlement.project_id == project_id)
    return list(db.scalars(q))


@router.get("/cc")
def cc_report(month: str | None = Month, project_id: str | None = None, db: Session = Depends(ws_db)):
    jails, items = names(db, Project, "code"), names(db, Item)
    lines = []
    for l, c in cc_lines(db, month, project_id):
        cc = cc_of(l)
        margin = money((l.rate - l.purchase_rate) / l.rate * 100) if l.purchase_rate is not None and l.rate else None
        lines.append({"id": l.id, "challan_id": c.id, "number": c.number, "date": c.date, "jail": jails.get(c.project_id),
                      "category": l.category, "item": items.get(l.item_id), "delivered": l.delivered,
                      "accepted": l.accepted, "cc": cc, "overridden": l.cc_qty is not None, "rate": l.rate,
                      "cc_value": money(cc * l.rate), "purchase_rate": l.purchase_rate, "margin": margin})
    paid = settlements(db, month, project_id)
    total, settled = sum(x["cc_value"] for x in lines), sum(s.amount for s in paid)
    everything = sum(money(cc_of(l) * l.rate) for l, _ in cc_lines(db, None, project_id))
    outstanding = everything - sum(s.amount for s in settlements(db, None, project_id))
    return {"lines": lines, "settlements": [{**row(s), "jail": jails.get(s.project_id)} for s in paid],
            "total": total, "settled": settled, "outstanding": outstanding}


@router.put("/challan-lines/{id}/cc")
def set_cc(id: str, data: CCIn, db: Session = Depends(ws_db)):
    line = load(db, ChallanLine, id, "challan line")
    line.cc_qty = data.cc_qty
    commit(db, "challan line")
    return {"cc": cc_of(line)}


def save_settlement(db: Session, s: CCSettlement, data: SettlementIn):
    load(db, Project, data.project_id, "jail")
    for k, v in data.model_dump().items():
        setattr(s, k, v)
    db.add(s)
    commit(db, "settlement")
    return row(s)


@router.post("/cc-settlements")
def add_settlement(data: SettlementIn, db: Session = Depends(ws_db)):
    return save_settlement(db, CCSettlement(), data)


@router.put("/cc-settlements/{id}")
def edit_settlement(id: str, data: SettlementIn, db: Session = Depends(ws_db)):
    return save_settlement(db, load(db, CCSettlement, id, "settlement"), data)


@router.delete("/cc-settlements/{id}")
def remove_settlement(id: str, db: Session = Depends(ws_db)):
    db.delete(load(db, CCSettlement, id, "settlement"))
    commit(db, "settlement")
    return {"ok": True}


@router.get("/cc-export")
def export_cc(month: str | None = Month, project_id: str | None = None, db: Session = Depends(ws_db)):
    r = cc_report(month, project_id, db)
    rows = [[x["date"], x["number"], x["jail"], x["category"], x["item"], x["delivered"], x["accepted"], x["cc"],
             x["rate"], x["cc_value"], x["purchase_rate"], x["margin"]] for x in r["lines"]]
    rows += [[None] * 9 + ["CC total", r["total"]], [None] * 9 + ["Settled", r["settled"]]]
    return xlsx_response(f"CC {month or 'all'}.xlsx",
                         ["Date", "DC no", "Jail", "Type", "Item", "Delivered", "Accepted", "CC qty", "Rate", "CC value",
                          "Purchase rate", "Margin %"], rows)
