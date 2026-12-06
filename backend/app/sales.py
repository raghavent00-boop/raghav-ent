"""Phase 4: sale invoices built from DCs, sale returns (credit notes) and payment-in, kept per
workspace, plus the files for Vyapar.

An invoice's amount is its taxable value (GST extra), as on the OVERALL sheet. The billing party
keeps share_pct of it (6%: "RAGHAV INVOICE" is the other 94%) and return_pct (12%) is to be
returned, so Raghav nets 82% of the amount."""
import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .challans import Month, by_name, final_qty, line_value, money, month_range, names, ws_db
from .excel import xlsx_response
from .masters import Clean, commit, load, row
from .models import (Challan, Company, Entry, Fund, Item, Party, PaymentIn, PaymentInLine, Project, PurchaseBill,
                     PurchaseDoc, SaleChallan, SaleInvoice, SaleLine)

router = APIRouter(prefix="/api/ws/{ws}")
Kind = Literal["invoice", "return"]
PAYMENT_IN = "Payment-in"  # source of the fund receipts made here
HOME_STATE = "Maharashtra"  # both companies are in Pune: a party elsewhere is billed IGST


# ---- shapes ----

class SLineIn(Clean):
    item_id: str
    qty: Decimal = Field(ge=0)
    rate: Decimal = Field(ge=0)  # GST extra
    gst_rate: Decimal | None = Field(None, ge=0, le=100)  # blank: the item's


class InvoiceIn(Clean):
    kind: Kind = "invoice"
    number: str = Field(min_length=1, max_length=50)
    date: dt.date
    billing_id: str | None = None  # blank: NCCF
    company_id: str | None = None  # blank: Raghav Enterprises
    project_id: str | None = None
    against_id: str | None = None  # a return: the invoice it reduces
    share_pct: Decimal = Field(Decimal(6), ge=0, le=100)
    return_pct: Decimal = Field(Decimal(12), ge=0, le=100)
    round_off: Decimal = Decimal(0)
    remark: str | None = None
    challan_ids: list[str] = []
    lines: list[SLineIn] = Field(min_length=1)


class PayLineIn(Clean):
    invoice_id: str | None = None
    invoice_no: str | None = Field(None, max_length=50)  # an invoice from before the app
    amount: Decimal = Field(gt=0)
    tds: Decimal = Field(Decimal(0), ge=0)
    gst: Decimal = Field(Decimal(0), ge=0)


class PayIn(Clean):
    date: dt.date
    billing_id: str | None = None  # blank: NCCF
    fund_id: str | None = None  # blank: the cheque is already on the payment sheet
    mode: str | None = Field(None, max_length=20)
    ref_no: str | None = Field(None, max_length=60)
    remark: str | None = None
    lines: list[PayLineIn] = Field(min_length=1)


# ---- invoices ----

def amounts(inv: SaleInvoice) -> dict:
    taxable = gst = Decimal(0)
    for l in inv.lines:
        t, g = line_value(l.qty, l.rate, l.gst_rate)
        taxable, gst = taxable + t, gst + g
    share, to_return = money(taxable * inv.share_pct / 100), money(taxable * inv.return_pct / 100)
    return {"taxable": taxable, "gst": gst, "total": taxable + gst + inv.round_off,
            "raghav": taxable - share, "to_return": to_return, "net": taxable - share - to_return}


def lookups(db: Session) -> dict:
    return {"parties": names(db, Party), "companies": names(db, Company), "jails": names(db, Project, "code"),
            "numbers": dict(db.execute(select(SaleInvoice.id, SaleInvoice.number)).all())}


def settled(db: Session, ids) -> tuple[dict, dict]:
    """Per invoice: amount settled by payment-in, and credit notes against it."""
    received: dict[str, Decimal] = defaultdict(Decimal)
    for inv_id, amount in db.execute(select(PaymentInLine.invoice_id, PaymentInLine.amount)
                                     .where(PaymentInLine.invoice_id.in_(ids))):
        received[inv_id] += amount
    credited: dict[str, Decimal] = defaultdict(Decimal)
    for r in db.scalars(select(SaleInvoice).options(selectinload(SaleInvoice.lines))
                        .where(SaleInvoice.against_id.in_(ids))):
        credited[r.against_id] += amounts(r)["total"]
    return received, credited


def summary(inv: SaleInvoice, lk: dict, received: dict, credited: dict) -> dict:
    a = amounts(inv)
    out = {**row(inv), **a, "billing": lk["parties"].get(inv.billing_id), "company": lk["companies"].get(inv.company_id),
           "jail": lk["jails"].get(inv.project_id), "against": lk["numbers"].get(inv.against_id),
           "line_count": len(inv.lines), "dc_count": len(inv.challans)}
    if inv.kind == "invoice":
        out.update(received=received[inv.id], credited=credited[inv.id],
                   balance=a["total"] - received[inv.id] - credited[inv.id])
    return out


def detail(db: Session, inv: SaleInvoice) -> dict:
    items = {i.id: i for i in db.scalars(select(Item))}
    lines = []
    for l in inv.lines:
        taxable, gst = line_value(l.qty, l.rate, l.gst_rate)
        item = items[l.item_id]
        lines.append({**row(l), "item_name": item.name, "unit": item.unit, "hsn": item.hsn,
                      "taxable": taxable, "gst": gst, "total": taxable + gst})
    dcs = db.execute(select(Challan.id, Challan.number, Challan.date)
                     .where(Challan.id.in_([s.challan_id for s in inv.challans])).order_by(Challan.number)).all()
    party = db.get(Party, inv.billing_id)
    return {**summary(inv, lookups(db), *settled(db, [inv.id])), "lines": lines,
            "challans": [{"id": i, "number": n, "date": d} for i, n, d in dcs],
            "billing_address": party.address, "billing_gstin": party.gstin}


def invoices_query(kind: str, month: str | None, billing_id: str | None):
    q = (select(SaleInvoice).options(selectinload(SaleInvoice.lines), selectinload(SaleInvoice.challans))
         .where(SaleInvoice.kind == kind).order_by(SaleInvoice.date, SaleInvoice.number))
    if month:
        start, end = month_range(month)
        q = q.where(SaleInvoice.date >= start, SaleInvoice.date < end)
    if billing_id:
        q = q.where(SaleInvoice.billing_id == billing_id)
    return q


def bump(number: str) -> str:
    """The number after this one, keeping its zeros: Nccf/26-27/01305 -> Nccf/26-27/01306."""
    m = re.search(r"(\d+)(\D*)$", number)
    return number[:m.start(1)] + str(int(m.group(1)) + 1).zfill(len(m.group(1))) + m.group(2) if m else ""


def billing_party(db: Session, billing_id: str | None) -> Party:
    party = load(db, Party, billing_id, "billing party") if billing_id else by_name(db, Party, "NCCF", "billing party")
    if party.type != "billing":
        raise HTTPException(400, "Pick the billing party (NCCF or M.P. Bhutada)")
    return party


def save_invoice(db: Session, inv: SaleInvoice, data: InvoiceIn) -> dict:
    kind = inv.kind or data.kind
    billing = billing_party(db, data.billing_id)
    company = load(db, Company, data.company_id, "company") if data.company_id else \
        by_name(db, Company, "Raghav Enterprises", "company")
    if data.project_id:
        load(db, Project, data.project_id, "jail")
    against = None
    if kind == "return":
        if data.challan_ids:
            raise HTTPException(400, "A sale return is not built from DCs")
        if data.against_id:
            against = load(db, SaleInvoice, data.against_id, "invoice")
            if against.kind != "invoice" or against.billing_id != billing.id:
                raise HTTPException(400, f"Pick one of {billing.name}'s invoices")
    what = "Invoice" if kind == "invoice" else "Credit note"
    if db.scalar(select(SaleInvoice.id).where(SaleInvoice.kind == kind, func.lower(SaleInvoice.number) == data.number.lower(),
                                              SaleInvoice.id != inv.id)):
        raise HTTPException(409, f"{what} {data.number} already exists")

    ids = list(dict.fromkeys(data.challan_ids))
    if len(set(db.scalars(select(Challan.id).where(Challan.id.in_(ids))))) != len(ids):
        raise HTTPException(400, "A picked DC no longer exists")
    taken = db.execute(select(Challan.number, SaleInvoice.number).join(SaleChallan, SaleChallan.challan_id == Challan.id)
                       .join(SaleInvoice, SaleInvoice.id == SaleChallan.invoice_id)
                       .where(Challan.id.in_(ids), SaleInvoice.id != inv.id)).first()
    if taken:
        raise HTTPException(409, f"DC {taken[0]} is already on invoice {taken[1]}")

    items = {i.id: i for i in db.scalars(select(Item))}
    lines = []
    for n, l in enumerate(data.lines, 1):
        if l.item_id not in items:
            raise HTTPException(400, f"Line {n}: pick an item from the list")
        gst = items[l.item_id].gst_rate if l.gst_rate is None else l.gst_rate
        lines.append(SaleLine(position=n, item_id=l.item_id, qty=l.qty, rate=l.rate, gst_rate=gst))

    old_links = {s.challan_id: s for s in inv.challans}  # loaded before the deletes below: it autoflushes
    for old in inv.lines:
        db.delete(old)  # explicit, so each removed line is in the audit log
    for cid, s in old_links.items():
        if cid not in ids:
            db.delete(s)
    for k in ("number", "date", "project_id", "share_pct", "return_pct", "round_off", "remark"):
        setattr(inv, k, getattr(data, k))
    inv.kind, inv.billing_id, inv.company_id, inv.against_id = kind, billing.id, company.id, against and against.id
    inv.lines = lines
    inv.challans = [old_links.get(cid) or SaleChallan(challan_id=cid) for cid in ids]  # kept links dodge the unique
    db.add(inv)
    commit(db, what.lower())
    return detail(db, inv)


@router.get("/sale-months")
def sale_months(kind: Kind = "invoice", db: Session = Depends(ws_db)):
    return sorted({f"{d:%Y-%m}" for d in db.scalars(select(SaleInvoice.date).where(SaleInvoice.kind == kind).distinct())},
                  reverse=True)


@router.get("/sale-invoices")
def list_invoices(kind: Kind = "invoice", month: str | None = Month, billing_id: str | None = None,
                  db: Session = Depends(ws_db)):
    invs = db.scalars(invoices_query(kind, month, billing_id)).all()
    lk, (received, credited) = lookups(db), settled(db, [i.id for i in invs])
    return [summary(i, lk, received, credited) for i in invs]


@router.get("/sale-invoice-number")
def next_number(kind: Kind = "invoice", billing_id: str | None = None, db: Session = Depends(ws_db)):
    """A suggestion: the billing party's last number, plus one."""
    q = select(SaleInvoice.number).where(SaleInvoice.kind == kind)
    if billing_id:
        q = q.where(SaleInvoice.billing_id == billing_id)
    last = db.scalar(q.order_by(SaleInvoice.date.desc(), SaleInvoice.created_at.desc()).limit(1))
    return {"number": bump(last) if last else ("1" if kind == "return" else "")}


@router.get("/sale-invoices/{id}")
def get_invoice(id: str, db: Session = Depends(ws_db)):
    return detail(db, load(db, SaleInvoice, id, "invoice"))


@router.post("/sale-invoices")
def add_invoice(data: InvoiceIn, db: Session = Depends(ws_db)):
    return save_invoice(db, SaleInvoice(), data)


@router.put("/sale-invoices/{id}")
def edit_invoice(id: str, data: InvoiceIn, db: Session = Depends(ws_db)):
    return save_invoice(db, load(db, SaleInvoice, id, "invoice"), data)


@router.delete("/sale-invoices/{id}")
def remove_invoice(id: str, db: Session = Depends(ws_db)):
    inv = load(db, SaleInvoice, id, "invoice")
    if db.scalar(select(PaymentInLine.id).where(PaymentInLine.invoice_id == id).limit(1)):
        raise HTTPException(409, "Payment-in is entered against this invoice: remove it first")
    if db.scalar(select(SaleInvoice.id).where(SaleInvoice.against_id == id).limit(1)):
        raise HTTPException(409, "A credit note is against this invoice: remove it first")
    db.delete(inv)
    commit(db, "invoice")
    return {"ok": True}


@router.get("/invoice-challans")
def invoice_challans(month: str | None = Month, project_id: str | None = None, db: Session = Depends(ws_db)):
    """DCs to pick for an invoice, each with its final value and the invoice it is already on."""
    q = select(Challan).options(selectinload(Challan.lines)).order_by(Challan.date, Challan.number)
    if month:
        start, end = month_range(month)
        q = q.where(Challan.date >= start, Challan.date < end)
    if project_id:
        q = q.where(Challan.project_id == project_id)
    on = dict(db.execute(select(SaleChallan.challan_id, SaleInvoice.id).join(SaleInvoice)).all())
    lk = lookups(db)
    return [{"id": c.id, "number": c.number, "date": c.date, "jail": lk["jails"].get(c.project_id),
             "category": c.category, "order_no": c.order_no,
             "final_value": money(sum(final_qty(l) * l.rate for l in c.lines)),
             "invoice_id": on.get(c.id), "invoice": lk["numbers"].get(on.get(c.id))} for c in db.scalars(q)]


@router.get("/invoice-challans/lines")
def invoice_lines(ids: list[str] = Query(), db: Session = Depends(ws_db)):
    """The picked DCs' final quantities, one line per item and rate, in DC order."""
    challans = db.scalars(select(Challan).options(selectinload(Challan.lines)).where(Challan.id.in_(ids))
                          .order_by(Challan.date, Challan.number)).all()
    if len(challans) != len(set(ids)):
        raise HTTPException(404, "A picked DC no longer exists")
    merged: dict[tuple, Decimal] = {}
    for c in challans:
        for l in c.lines:
            if q := final_qty(l):
                key = (l.item_id, l.rate, l.gst_rate)
                merged[key] = merged.get(key, Decimal(0)) + q
    items = {i.id: i for i in db.scalars(select(Item))}
    return [{"item_id": i, "item_name": items[i].name, "unit": items[i].unit, "qty": q, "rate": r, "gst_rate": g}
            for (i, r, g), q in merged.items()]


@router.get("/sale-invoices-export")
def export_invoices(kind: Kind = "invoice", month: str | None = Month, billing_id: str | None = None,
                    db: Session = Depends(ws_db)):
    """Like the OVERALL sheet: each invoice's amount, Raghav's share and what is to be returned."""
    rows = list_invoices(kind, month, billing_id, db)
    sums = lambda k: sum((r[k] for r in rows), Decimal(0))  # noqa: E731
    if kind == "return":
        heads = ["SR NO", "Credit note no", "Date", "Billed to", "Against invoice", "Amount", "GST", "Total"]
        out = [[n, r["number"], r["date"], r["billing"], r["against"], r["taxable"], r["gst"], r["total"]]
               for n, r in enumerate(rows, 1)]
        out.append(["TOTAL", None, None, None, None, sums("taxable"), sums("gst"), sums("total")])
        return xlsx_response(f"Sale returns {month or 'all'}.xlsx", heads, out)
    heads = ["SR NO", "Invoice no", "Date", "Billed to", "Jail", "DCs", "Amount", "GST", "Total", "Raghav invoice",
             "To be returned", "Raghav net", "Received", "Balance"]
    keys = ("taxable", "gst", "total", "raghav", "to_return", "net", "received", "balance")
    out = [[n, r["number"], r["date"], r["billing"], r["jail"], r["dc_count"], *(r[k] for k in keys)]
           for n, r in enumerate(rows, 1)]
    out.append(["TOTAL", None, None, None, None, None, *(sums(k) for k in keys)])
    return xlsx_response(f"Sale invoices {month or 'all'}.xlsx", heads, out)


# ---- payment-in ----

def payment_out(p: PaymentIn, lk: dict) -> dict:
    sums = {k: sum((getattr(l, k) for l in p.lines), Decimal(0)) for k in ("amount", "tds", "gst")}
    return {**row(p), **sums, "cheque": sums["amount"] - sums["tds"] - sums["gst"],
            "billing": lk["parties"].get(p.billing_id), "fund": lk["funds"].get(p.fund_id),
            "lines": [{**row(l), "cheque": l.amount - l.tds - l.gst} for l in p.lines]}


def pay_lookups(db: Session) -> dict:
    return {"parties": names(db, Party), "funds": names(db, Fund)}


def save_payment(db: Session, p: PaymentIn, data: PayIn) -> dict:
    billing = billing_party(db, data.billing_id)
    fund = load(db, Fund, data.fund_id, "fund") if data.fund_id else None
    lines = []
    for n, l in enumerate(data.lines, 1):
        if l.tds + l.gst >= l.amount:
            raise HTTPException(400, f"Line {n}: TDS and GST are more than the amount")
        inv = load(db, SaleInvoice, l.invoice_id, "invoice") if l.invoice_id else l.invoice_no and db.scalar(
            select(SaleInvoice).where(SaleInvoice.kind == "invoice", func.lower(SaleInvoice.number) == l.invoice_no.lower()))
        if inv and (inv.kind != "invoice" or inv.billing_id != billing.id):
            raise HTTPException(400, f"Line {n}: that is not one of {billing.name}'s invoices")
        if not inv and not l.invoice_no:
            raise HTTPException(400, f"Line {n}: pick the invoice or type its number")
        lines.append(PaymentInLine(position=n, invoice_id=inv and inv.id, invoice_no=inv.number if inv else l.invoice_no,
                                   amount=l.amount, tds=l.tds, gst=l.gst))
    for old in p.lines:
        db.delete(old)
    for k in ("date", "mode", "ref_no", "remark"):
        setattr(p, k, getattr(data, k))
    p.billing_id, p.fund_id, p.lines = billing.id, fund and fund.id, lines

    entry = db.get(Entry, p.entry_id) if p.entry_id else None
    if fund:  # the cheque goes into the fund's ledger as a receipt, kept in step with this
        entry = entry or Entry(kind="receipt", source=PAYMENT_IN)
        cheque = sum((l.amount - l.tds - l.gst for l in lines), Decimal(0))
        entry.date, entry.fund_id, entry.amount, entry.party_id, entry.name = p.date, fund.id, cheque, billing.id, billing.name
        entry.mode, entry.ref_no, entry.remark, entry.workspace = p.mode, p.ref_no, p.remark, db.info["workspace"]
        entry.against = ("Invoices " + ", ".join(l.invoice_no for l in lines))[:200]
        db.add(entry)
        db.flush()
        p.entry_id = entry.id
    elif entry:
        db.delete(entry)
        p.entry_id = None
    db.add(p)
    commit(db, "payment")
    return payment_out(p, pay_lookups(db))


def payments_query(month: str | None, billing_id: str | None):
    q = select(PaymentIn).options(selectinload(PaymentIn.lines)).order_by(PaymentIn.date, PaymentIn.created_at)
    if month:
        start, end = month_range(month)
        q = q.where(PaymentIn.date >= start, PaymentIn.date < end)
    if billing_id:
        q = q.where(PaymentIn.billing_id == billing_id)
    return q


@router.get("/payment-in-months")
def payment_months(db: Session = Depends(ws_db)):
    return sorted({f"{d:%Y-%m}" for d in db.scalars(select(PaymentIn.date).distinct())}, reverse=True)


@router.get("/payments-in")
def list_payments(month: str | None = Month, billing_id: str | None = None, db: Session = Depends(ws_db)):
    lk = pay_lookups(db)
    return [payment_out(p, lk) for p in db.scalars(payments_query(month, billing_id))]


@router.get("/payments-in/{id}")
def get_payment(id: str, db: Session = Depends(ws_db)):
    return payment_out(load(db, PaymentIn, id, "payment"), pay_lookups(db))


@router.post("/payments-in")
def add_payment(data: PayIn, db: Session = Depends(ws_db)):
    return save_payment(db, PaymentIn(), data)


@router.put("/payments-in/{id}")
def edit_payment(id: str, data: PayIn, db: Session = Depends(ws_db)):
    return save_payment(db, load(db, PaymentIn, id, "payment"), data)


@router.delete("/payments-in/{id}")
def remove_payment(id: str, db: Session = Depends(ws_db)):
    p = load(db, PaymentIn, id, "payment")
    if p.entry_id and (e := db.get(Entry, p.entry_id)):
        db.delete(e)
    db.delete(p)
    commit(db, "payment")
    return {"ok": True}


@router.get("/payments-in-export")
def export_payments(month: str | None = Month, billing_id: str | None = None, db: Session = Depends(ws_db)):
    """Like the YOJ payment sheet: each invoice settled, less TDS and GST, and the cheque amount."""
    rows, n = [], 0
    for p in list_payments(month, billing_id, db):
        for l in p["lines"]:
            n += 1
            rows.append([n, p["date"], p["billing"], p["ref_no"], p["fund"], l["invoice_no"], l["amount"], l["tds"],
                         l["gst"], l["cheque"]])
    rows.append(["TOTAL", None, None, None, None, None, *(sum((r[i] for r in rows), Decimal(0)) for i in range(6, 10))])
    return xlsx_response(f"Payment-in {month or 'all'}.xlsx",
                         ["SR NO", "Date", "From", "Cheque / UTR", "Fund", "Invoice no", "Amount", "TDS", "GST",
                          "Cheque amount"], rows)


# ---- files for Vyapar ----
# Vyapar has no import for sale or purchase transactions, so this is the bulk-upload layout of
# Vyapar TaxOne (which posts to Tally), one row per item line; it also serves for typing the
# bills into Vyapar in the same order.

VYAPAR_HEADS = ["Reference No", "Invoice Date", "Party Name", "{} Ledger", "Name of Item", "Qty", "Rate", "Amount",
                "GST No", "Place of Supply", "CGST", "SGST", "IGST", "Total Amount"]
Vyapar = Literal["sales", "sale-returns", "purchases", "purchase-returns"]


def pct(rate: Decimal) -> str:
    return f"{rate.normalize():f}"


def vyapar_row(number, day, party: Party, ledger: str, item: str, qty, rate, gst_rate) -> list:
    taxable, gst = line_value(qty, rate, gst_rate)
    local = (party.state or HOME_STATE).strip().lower() == HOME_STATE.lower()
    half = money(gst / 2)
    taxes = [half, gst - half, Decimal(0)] if local else [Decimal(0), Decimal(0), gst]
    return [number, f"{day:%d-%m-%Y}", party.name, f"{'Local' if local else 'Interstate'} {ledger} GST {pct(gst_rate)}%",
            item, qty, rate, taxable, party.gstin, party.state or HOME_STATE, *taxes, taxable + gst]


def round_row(number, day, party: Party, ledger: str, amount: Decimal) -> list:
    return [number, f"{day:%d-%m-%Y}", party.name, ledger, "Round Off", None, None, amount, None, None, None, None,
            None, amount]


@router.get("/vyapar-export")
def vyapar_export(what: Vyapar = "sales", month: str | None = Month, db: Session = Depends(ws_db)):
    parties = {p.id: p for p in db.scalars(select(Party))}
    items = names(db, Item)
    sale = what.startswith("sale")
    ledger = "Sales" if sale else "Purchase"
    rows = []

    def span(q, col):
        if month:
            start, end = month_range(month)
            q = q.where(col >= start, col < end)
        return q

    if sale:
        kind = "invoice" if what == "sales" else "return"
        for inv in db.scalars(invoices_query(kind, month, None)):
            party = parties[inv.billing_id]
            rows += [vyapar_row(inv.number, inv.date, party, ledger, items[l.item_id], l.qty, l.rate, l.gst_rate)
                     for l in inv.lines]
            if inv.round_off:
                rows.append(round_row(inv.number, inv.date, party, ledger, inv.round_off))
    elif what == "purchases":
        q = span(select(PurchaseBill).options(selectinload(PurchaseBill.lines)), PurchaseBill.date)
        for b in db.scalars(q.order_by(PurchaseBill.date, PurchaseBill.bill_no)):
            party = parties[b.party_id]
            rows += [vyapar_row(b.bill_no, b.date, party, ledger, items.get(l.item_id, l.vendor_item), l.qty, l.rate,
                                l.gst_rate) for l in b.lines]
            if b.round_off:
                rows.append(round_row(b.bill_no, b.date, party, ledger, b.round_off))
    else:
        q = span(select(PurchaseDoc).options(selectinload(PurchaseDoc.lines)).where(PurchaseDoc.kind == "return"),
                 PurchaseDoc.date)
        for d in db.scalars(q.order_by(PurchaseDoc.date, PurchaseDoc.number)):
            party = parties[d.party_id]
            rows += [vyapar_row(d.number, d.date, party, ledger, items[l.item_id], l.qty, l.rate, l.gst_rate)
                     for l in d.lines]
    heads = [h.format("Sales" if sale else "Purchase") for h in VYAPAR_HEADS]
    label = {"sales": "Sales", "sale-returns": "Sale returns", "purchases": "Purchases",
             "purchase-returns": "Purchase returns"}[what]
    return xlsx_response(f"Vyapar {label} {month or 'all'}.xlsx", heads, rows)
