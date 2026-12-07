"""Phase 3: purchase bills, kept per workspace (Phase 4 adds purchase orders and returns). Each line keeps the vendor's own name for the item;
the vendor-name mapping (shared by all workspaces) matches it to one of your items, learning from
each pick. A name not matched yet is flagged on the bill."""
import datetime as dt
from collections import defaultdict
from decimal import Decimal

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .challans import Month, by_name, line_value, month_range, names, ws_db
from .excel import xlsx_response
from .history import item_key
from .masters import Clean, IfMatch, RecordId, check_version, commit, load, row, snapshot, version, ws_item, ws_items
from .models import Company, Entry, Item, Party, Project, PurchaseBill, PurchaseDoc, PurchaseDocLine, PurchaseLine, VendorItemName

router = APIRouter(prefix="/api/ws/{ws}")


class PLineIn(Clean):
    vendor_item: str = Field(min_length=1, max_length=200)
    item_id: str | None = None  # blank: matched by the vendor-name mapping, else flagged
    qty: Decimal = Field(ge=0)
    rate: Decimal = Field(ge=0)  # GST extra
    gst_rate: Decimal | None = Field(None, ge=0, le=100)  # blank: the item's


class BillIn(Clean):
    party_id: str
    bill_no: str | None = Field(None, max_length=50)  # Gat 2 only: blank takes the next number
    date: dt.date
    company_id: str | None = None  # blank: Raghav Enterprises
    project_id: str | None = None  # purchased for: the jail
    round_off: Decimal = Decimal(0)
    remark: str | None = None
    attachment: str | None = Field(None, max_length=100)
    lines: list[PLineIn] = Field(min_length=1)


def bill_total(b: PurchaseBill) -> Decimal:
    return sum((sum(line_value(l.qty, l.rate, l.gst_rate)) for l in b.lines), Decimal(0)) + b.round_off


def paid_on(db: Session, bill_ids) -> dict[str, Decimal]:
    paid: dict[str, Decimal] = defaultdict(Decimal)
    for bill_id, amount in db.execute(select(Entry.bill_id, Entry.amount).where(
            Entry.kind == "payment", Entry.bill_id.in_(bill_ids))):
        paid[bill_id] += amount
    return paid


def returned_on(db: Session, bill_ids) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for d in db.scalars(select(PurchaseDoc).options(selectinload(PurchaseDoc.lines))
                        .where(PurchaseDoc.kind == "return", PurchaseDoc.bill_id.in_(bill_ids))):
        out[d.bill_id] += doc_total(d)
    return out


def summary(b: PurchaseBill, lk: dict, paid: dict, returned: dict) -> dict:
    total = bill_total(b)
    return {**row(b), "vendor": lk["vendors"].get(b.party_id), "company": lk["companies"].get(b.company_id),
            "jail": lk["jails"].get(b.project_id), "line_count": len(b.lines), "unmatched": sum(l.item_id is None for l in b.lines),
            "total": total, "paid": paid[b.id], "returned": returned[b.id], "balance": total - paid[b.id] - returned[b.id]}


def lookups(db: Session) -> dict:
    return {"vendors": names(db, Party), "companies": names(db, Company), "jails": names(db, Project, "code")}


def detail(db: Session, b: PurchaseBill) -> dict:
    items = {i.id: i for i in db.scalars(select(Item))}
    lines = []
    for l in b.lines:
        taxable, gst = line_value(l.qty, l.rate, l.gst_rate)
        item = items.get(l.item_id)
        lines.append({**row(l), "item_name": item and item.name, "unit": item and item.unit,
                      "taxable": taxable, "gst": gst, "total": taxable + gst})
    return {**summary(b, lookups(db), paid_on(db, [b.id]), returned_on(db, [b.id])), "lines": lines,
            "version": version(snapshot(b, b.lines))}


def mapped_item(db: Session, vendor_id: str, name: str) -> VendorItemName | None:
    return db.scalar(select(VendorItemName).where(
        VendorItemName.vendor_id == vendor_id, func.lower(VendorItemName.vendor_name) == name.lower()))


def learn(db: Session, vendor_id: str, name: str, item: Item):
    """Remember the vendor's name for an item, unless it is the item's own name."""
    if item_key(name) == item_key(item.name):
        return
    m = mapped_item(db, vendor_id, name)
    if m:
        m.item_id = item.id
    else:
        db.add(VendorItemName(vendor_id=vendor_id, vendor_name=name, item_id=item.id))


AUTO_NUMBERED = ("gat2",)  # Gat 2 numbers its purchase bills itself; elsewhere it is the vendor's bill number


def next_bill_no(db: Session) -> str:
    return str(max((int(n) for n in db.scalars(select(PurchaseBill.bill_no)) if n.isdecimal()), default=0) + 1)


def save_bill(db: Session, b: PurchaseBill | None, data: BillIn) -> dict:
    vendor = load(db, Party, data.party_id, "vendor")
    if vendor.type != "vendor":
        raise HTTPException(400, "Pick a vendor")
    company = load(db, Company, data.company_id, "company") if data.company_id else \
        by_name(db, Company, "Raghav Enterprises", "company")
    if data.project_id:
        load(db, Project, data.project_id, "jail")
    bill_no = data.bill_no
    if not bill_no:
        if db.info["workspace"] not in AUTO_NUMBERED:
            raise HTTPException(400, "Enter the vendor's bill number")
        bill_no = (b and b.bill_no) or next_bill_no(db)
    dup = select(PurchaseBill.id).where(PurchaseBill.bill_no == bill_no, PurchaseBill.id != (b and b.id))
    if db.scalar(dup.where(PurchaseBill.party_id == vendor.id)):
        raise HTTPException(409, f"{vendor.name} bill {bill_no} is already entered")
    # Gat 2's own numbers are one sequence across vendors; a bill keeping its old number is let through,
    # since bills entered before auto-numbering carry vendor numbers that may clash.
    # shortcut: two blank saves at the same instant can still get the same number; add a unique index if that bites.
    if db.info["workspace"] in AUTO_NUMBERED and bill_no != (b and b.bill_no) and db.scalar(dup):
        raise HTTPException(409, f"Bill {bill_no} is already entered, use the next number {next_bill_no(db)}")
    items = ws_items(db)
    by_key = {item_key(i.name): i.id for i in items.values()}
    lines = []
    for n, l in enumerate(data.lines, 1):
        item_id = l.item_id
        if item_id:
            learn(db, vendor.id, l.vendor_item, ws_item(db, items, item_id, n))
        else:
            m = mapped_item(db, vendor.id, l.vendor_item)
            item_id = m.item_id if m and m.item_id in items else by_key.get(item_key(l.vendor_item))
        gst = l.gst_rate if l.gst_rate is not None else items[item_id].gst_rate if item_id else Decimal(0)
        lines.append(PurchaseLine(position=n, vendor_item=l.vendor_item, item_id=item_id, qty=l.qty, rate=l.rate,
                                  gst_rate=gst))
    b = b or PurchaseBill()
    for old in b.lines:
        db.delete(old)  # explicit, so each removed line is in the audit log
    for k in ("date", "project_id", "round_off", "remark", "attachment"):
        setattr(b, k, getattr(data, k))
    b.bill_no, b.party_id, b.company_id, b.lines = bill_no, vendor.id, company.id, lines
    db.add(b)
    commit(db, "bill")
    return detail(db, b)


def bills_query(month: str | None, party_id: str | None):
    q = select(PurchaseBill).options(selectinload(PurchaseBill.lines)).order_by(PurchaseBill.date, PurchaseBill.bill_no)
    if month:
        start, end = month_range(month)
        q = q.where(PurchaseBill.date >= start, PurchaseBill.date < end)
    if party_id:
        q = q.where(PurchaseBill.party_id == party_id)
    return q


@router.get("/purchase-months")
def purchase_months(db: Session = Depends(ws_db)):
    return sorted({f"{d:%Y-%m}" for d in db.scalars(select(PurchaseBill.date).distinct())}, reverse=True)


@router.get("/purchase-bills")
def list_bills(month: str | None = Month, party_id: str | None = None, db: Session = Depends(ws_db)):
    bills = db.scalars(bills_query(month, party_id)).all()
    ids = [b.id for b in bills]
    lk, paid, returned = lookups(db), paid_on(db, ids), returned_on(db, ids)
    return [summary(b, lk, paid, returned) for b in bills]


@router.get("/purchase-bill-defaults")
def bill_defaults(db: Session = Depends(ws_db)):
    """For a new bill: Gat 2's next number, and the jail of the last bill that named one."""
    last = db.scalar(select(PurchaseBill.project_id).where(PurchaseBill.project_id.is_not(None))
                     .order_by(PurchaseBill.created_at.desc()).limit(1))
    return {"bill_no": next_bill_no(db) if db.info["workspace"] in AUTO_NUMBERED else None, "project_id": last}


@router.get("/purchase-bills/{id}")
def get_bill(id: str, db: Session = Depends(ws_db)):
    return detail(db, load(db, PurchaseBill, id, "bill"))


@router.post("/purchase-bills")
def add_bill(data: BillIn, db: Session = Depends(ws_db), rid: str | None = RecordId):
    if rid and (b := db.get(PurchaseBill, rid)):
        return detail(db, b)  # sent again from a device's outbox: the first one stands
    return save_bill(db, PurchaseBill(id=rid) if rid else None, data)


@router.put("/purchase-bills/{id}")
def edit_bill(id: str, data: BillIn, db: Session = Depends(ws_db), if_match: str | None = IfMatch):
    b = load(db, PurchaseBill, id, "bill")
    check_version(if_match, snapshot(b, b.lines))
    return save_bill(db, b, data)


@router.delete("/purchase-bills/{id}")
def remove_bill(id: str, db: Session = Depends(ws_db)):
    b = load(db, PurchaseBill, id, "bill")
    if db.scalar(select(Entry.id).where(Entry.bill_id == id).limit(1)):
        raise HTTPException(409, "Payments are entered against this bill: remove them first")
    if db.scalar(select(PurchaseDoc.id).where(PurchaseDoc.bill_id == id).limit(1)):
        raise HTTPException(409, "A purchase return is against this bill: remove it first")
    db.delete(b)
    commit(db, "bill")
    return {"ok": True}


@router.get("/purchase-bills-export")
def export_bills(month: str | None = Month, party_id: str | None = None, db: Session = Depends(ws_db)):
    lk, items = lookups(db), names(db, Item)
    rows = []
    for b in db.scalars(bills_query(month, party_id)):
        for l in b.lines:
            taxable, gst = line_value(l.qty, l.rate, l.gst_rate)
            rows.append([b.date, lk["vendors"].get(b.party_id), b.bill_no, lk["companies"].get(b.company_id),
                         lk["jails"].get(b.project_id), l.vendor_item, items.get(l.item_id, "NOT MATCHED"), l.qty, l.rate, taxable, l.gst_rate, gst,
                         taxable + gst])
        if b.round_off:
            rows.append([b.date, lk["vendors"].get(b.party_id), b.bill_no, None, None, "Round off", None, None, None, None,
                         None, None, b.round_off])
    return xlsx_response(f"Purchase bills {month or 'all'}.xlsx",
                         ["Date", "Vendor", "Bill no", "Billed to", "Purchased for", "Vendor's item name", "Item", "Qty", "Rate",
                          "Taxable", "GST %", "GST", "Total"], rows)


# ---- Phase 4: purchase orders and purchase returns (debit notes) ----

DocKind = Literal["order", "return"]
DOC_NAME = {"order": "purchase order", "return": "purchase return"}


class DocLineIn(Clean):
    item_id: str
    qty: Decimal = Field(ge=0)
    rate: Decimal = Field(ge=0)  # GST extra
    gst_rate: Decimal | None = Field(None, ge=0, le=100)  # blank: the item's


class DocIn(Clean):
    number: str | None = Field(None, max_length=50)  # blank: the next number
    party_id: str
    date: dt.date
    company_id: str | None = None  # blank: Raghav Enterprises
    bill_id: str | None = None  # a return: the bill it is against
    supply_to: str | None = Field(None, max_length=150)  # an order: where the vendor delivers
    remark: str | None = None
    lines: list[DocLineIn] = Field(min_length=1)


def doc_total(d: PurchaseDoc) -> Decimal:
    return sum((sum(line_value(l.qty, l.rate, l.gst_rate)) for l in d.lines), Decimal(0))


def doc_out(d: PurchaseDoc, lk: dict) -> dict:
    return {**row(d), "vendor": lk["vendors"].get(d.party_id), "company": lk["companies"].get(d.company_id),
            "bill_no": lk["bills"].get(d.bill_id), "line_count": len(d.lines), "total": doc_total(d)}


def doc_lookups(db: Session) -> dict:
    return {**lookups(db), "bills": dict(db.execute(select(PurchaseBill.id, PurchaseBill.bill_no)).all())}


def doc_detail(db: Session, d: PurchaseDoc) -> dict:
    items = {i.id: i for i in db.scalars(select(Item))}
    lines = []
    for l in d.lines:
        taxable, gst = line_value(l.qty, l.rate, l.gst_rate)
        item = items[l.item_id]
        lines.append({**row(l), "item_name": item.name, "unit": item.unit, "hsn": item.hsn,
                      "taxable": taxable, "gst": gst, "total": taxable + gst})
    vendor = db.get(Party, d.party_id)
    return {**doc_out(d, doc_lookups(db)), "lines": lines, "vendor_address": vendor.address, "vendor_gstin": vendor.gstin}


def save_doc(db: Session, kind: str, d: PurchaseDoc, data: DocIn) -> dict:
    vendor = load(db, Party, data.party_id, "vendor")
    if vendor.type != "vendor":
        raise HTTPException(400, "Pick a vendor")
    company = load(db, Company, data.company_id, "company") if data.company_id else \
        by_name(db, Company, "Raghav Enterprises", "company")
    if data.bill_id:
        if kind != "return":
            raise HTTPException(400, "Only a return is against a bill")
        if load(db, PurchaseBill, data.bill_id, "bill").party_id != vendor.id:
            raise HTTPException(400, "That bill is from another vendor")
    taken = list(db.scalars(select(PurchaseDoc.number).where(PurchaseDoc.kind == kind, PurchaseDoc.id != d.id)))
    number = data.number or d.number or str(max((int(n) for n in taken if n.isdigit()), default=0) + 1)
    if number.lower() in {n.lower() for n in taken}:
        raise HTTPException(409, f"{DOC_NAME[kind].capitalize()} {number} already exists")
    items = ws_items(db)
    lines = []
    for n, l in enumerate(data.lines, 1):
        gst = ws_item(db, items, l.item_id, n).gst_rate if l.gst_rate is None else l.gst_rate
        lines.append(PurchaseDocLine(position=n, item_id=l.item_id, qty=l.qty, rate=l.rate, gst_rate=gst))
    for old in d.lines:
        db.delete(old)
    d.kind, d.number, d.date, d.party_id, d.company_id = kind, number, data.date, vendor.id, company.id
    d.bill_id, d.remark, d.lines = data.bill_id, data.remark, lines
    d.supply_to = data.supply_to if kind == "order" else None
    db.add(d)
    commit(db, DOC_NAME[kind])
    return doc_detail(db, d)


def docs_query(kind: str, month: str | None, party_id: str | None):
    q = (select(PurchaseDoc).options(selectinload(PurchaseDoc.lines)).where(PurchaseDoc.kind == kind)
         .order_by(PurchaseDoc.date, PurchaseDoc.created_at))
    if month:
        start, end = month_range(month)
        q = q.where(PurchaseDoc.date >= start, PurchaseDoc.date < end)
    if party_id:
        q = q.where(PurchaseDoc.party_id == party_id)
    return q


def load_doc(db: Session, kind: str, id: str) -> PurchaseDoc:
    d = load(db, PurchaseDoc, id, DOC_NAME[kind])
    if d.kind != kind:
        raise HTTPException(404, f"That {DOC_NAME[kind]} no longer exists")
    return d


@router.get("/purchase-doc-months/{kind}")
def doc_months(kind: DocKind, db: Session = Depends(ws_db)):
    return sorted({f"{d:%Y-%m}" for d in db.scalars(select(PurchaseDoc.date).where(PurchaseDoc.kind == kind).distinct())},
                  reverse=True)


@router.get("/purchase-docs/{kind}")
def list_docs(kind: DocKind, month: str | None = Month, party_id: str | None = None, db: Session = Depends(ws_db)):
    lk = doc_lookups(db)
    return [doc_out(d, lk) for d in db.scalars(docs_query(kind, month, party_id))]


@router.get("/purchase-docs/{kind}/{id}")
def get_doc(kind: DocKind, id: str, db: Session = Depends(ws_db)):
    return doc_detail(db, load_doc(db, kind, id))


@router.post("/purchase-docs/{kind}")
def add_doc(kind: DocKind, data: DocIn, db: Session = Depends(ws_db)):
    return save_doc(db, kind, PurchaseDoc(), data)


@router.put("/purchase-docs/{kind}/{id}")
def edit_doc(kind: DocKind, id: str, data: DocIn, db: Session = Depends(ws_db)):
    return save_doc(db, kind, load_doc(db, kind, id), data)


@router.delete("/purchase-docs/{kind}/{id}")
def remove_doc(kind: DocKind, id: str, db: Session = Depends(ws_db)):
    db.delete(load_doc(db, kind, id))
    commit(db, DOC_NAME[kind])
    return {"ok": True}


@router.get("/purchase-docs-export/{kind}")
def export_docs(kind: DocKind, month: str | None = Month, party_id: str | None = None, db: Session = Depends(ws_db)):
    lk, items = doc_lookups(db), names(db, Item)
    rows = []
    for d in db.scalars(docs_query(kind, month, party_id)):
        for l in d.lines:
            taxable, gst = line_value(l.qty, l.rate, l.gst_rate)
            rows.append([d.number, d.date, lk["vendors"].get(d.party_id), lk["bills"].get(d.bill_id),
                         items.get(l.item_id), l.qty, l.rate, taxable, l.gst_rate, gst, taxable + gst])
    name = "Purchase orders" if kind == "order" else "Purchase returns"
    return xlsx_response(f"{name} {month or 'all'}.xlsx", ["No", "Date", "Vendor", "Against bill", "Item", "Qty", "Rate",
                                                             "Taxable", "GST %", "GST", "Total"], rows)
