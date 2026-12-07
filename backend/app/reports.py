"""Phase 6: the dashboards (each workspace, and Overall), the reports and the daily checklist.
A report is a table that shows on screen and exports to Excel. Figures follow the monthly sheets:
sales = DC final qty x rate (GST extra); bought = delivered qty x purchase rate (the sheets' TOTAL PURCHASE);
margin = rate against purchase rate on what is billed (final qty), on lines that have a purchase rate;
CC = (delivered - accepted) x rate."""
import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from .auth import current_user, get_db
from .challans import Month, cc_lines, cc_of, final_qty, money, month_range, names, ws_db
from .db import WORKSPACES, workspace_session
from .excel import xlsx_response
from .masters import commit, load
from .models import (CHECKLIST, CCSettlement, Challan, ChallanLine, ChecklistTick, Entry, Fund, Item, Party, PaymentIn,
                     Project, PurchaseBill, PurchaseDoc, SaleChallan, SaleInvoice, User)
from .money import balances, pending_payments, signed
from .purchases import bill_total, doc_total, paid_on, returned_on
from .sales import PAYMENT_IN, amounts, settled

router = APIRouter(prefix="/api")
ZERO = Decimal(0)
WS_NAME = {"canteen": "Canteen", "gat1": "Gat 1", "gat2": "Gat 2"}


def inr(x) -> str:
    """Rs in Indian grouping, for notes: 12,34,567.50"""
    whole, frac = f"{abs(x):.2f}".split(".")
    if len(whole) > 3:
        whole = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", whole[:-3]) + "," + whole[-3:]
    return ("-" if x < 0 else "") + "₹" + whole + "." + frac


def pct(part, whole):
    return round(part / whole * 100, 1) if whole else None


# ---- DC figures ----

def dc_lines(db: Session, start: dt.date, end: dt.date, project_id=None, category=None):
    q = select(ChallanLine, Challan).join(Challan, ChallanLine.challan_id == Challan.id) \
        .where(Challan.date >= start, Challan.date <= end)
    if project_id:
        q = q.where(Challan.project_id == project_id)
    if category:
        q = q.where(ChallanLine.category == category)  # by line: one DC can carry dry and wet
    return db.execute(q.order_by(Challan.date, Challan.number, ChallanLine.position)).all()


def figures(l: ChallanLine) -> dict[str, Decimal]:
    pr, sales = l.purchase_rate, money(final_qty(l) * l.rate)
    return {"delivered": money(l.delivered * l.rate), "accepted": money(l.accepted * l.rate), "sales": sales,
            "cc": money(cc_of(l) * l.rate), "bought": money(l.delivered * pr) if pr is not None else ZERO,
            "costed": sales if pr is not None else ZERO, "cost": money(final_qty(l) * pr) if pr is not None else ZERO}


def add(into: dict, f: dict):
    for k, v in f.items():
        into[k] += v
    return into


def sums():
    return defaultdict(Decimal)


PROFIT_HEADS = ["Sales", "Cost at purchase rate", "Profit", "Margin %", "Sales with no purchase rate"]


def profit_cols(t: dict) -> list:
    return [t["sales"], t["cost"], t["costed"] - t["cost"], pct(t["costed"] - t["cost"], t["costed"]),
            t["sales"] - t["costed"]]


def supplier(l: ChallanLine, items: dict, vendors: dict) -> str:
    item = items.get(l.item_id)
    return (l.supplier or "").strip().upper() or vendors.get(item and item.default_vendor_id) or "Not recorded"


def cc_outstanding(db: Session, project_id=None) -> Decimal:
    owed = sum((money(cc_of(l) * l.rate) for l, _ in cc_lines(db, None, project_id)), ZERO)
    q = select(CCSettlement.amount)
    if project_id:
        q = q.where(CCSettlement.project_id == project_id)
    return owed - sum(db.scalars(q), ZERO)


# ---- dashboards ----

def ws_summary(db: Session, start: dt.date, end: dt.date) -> dict:
    jails = names(db, Project, "code")
    t, by_day, split, dcs = sums(), sums(), defaultdict(sums), set()
    for l, c in dc_lines(db, start, end):
        f = figures(l)
        add(t, f)
        by_day[c.date] += f["sales"]
        add(split[c.project_id, l.category], f)
        dcs.add(c.id)
    invoices = list(db.scalars(select(SaleInvoice).options(selectinload(SaleInvoice.lines))
                               .where(SaleInvoice.kind == "invoice")))
    received, credited = settled(db, [i.id for i in invoices])
    unbilled = select(Challan.id).where(Challan.id.not_in(select(SaleChallan.challan_id)))
    not_invoiced = sum((money(final_qty(l) * l.rate) for l in
                        db.scalars(select(ChallanLine).where(ChallanLine.challan_id.in_(unbilled)))), ZERO)
    bills = sum((bill_total(b) for b in db.scalars(select(PurchaseBill).options(selectinload(PurchaseBill.lines))
                                                   .where(PurchaseBill.date >= start, PurchaseBill.date <= end))), ZERO)
    return {"sales": t["sales"], "bought": t["bought"], "costed": t["costed"], "cost": t["cost"],
            "margin": pct(t["costed"] - t["cost"], t["costed"]), "cc": t["cc"], "dc_count": len(dcs), "bills": bills,
            "cc_pending": cc_outstanding(db), "not_invoiced": not_invoiced,
            "receivable": sum((amounts(i)["total"] - received[i.id] - credited[i.id] for i in invoices), ZERO),
            "by_day": [{"date": d, "sales": v} for d, v in sorted(by_day.items())],
            "split": [{"jail": jails.get(p), "category": cat, "sales": s["sales"],
                       "margin": pct(s["costed"] - s["cost"], s["costed"])}
                      for (p, cat), s in sorted(split.items(), key=lambda kv: (jails.get(kv[0][0]) or "", kv[0][1]))]}


def month_period(month: str | None) -> tuple[dt.date, dt.date]:
    start, after = month_range(month or f"{dt.date.today():%Y-%m}")
    return start, after - dt.timedelta(days=1)


def dc_months(db: Session) -> set[str]:
    return {f"{d:%Y-%m}" for d in db.scalars(select(Challan.date).distinct())}


def newest(months: set[str], month: str | None) -> str:
    """The month asked for, else the newest month with DCs, else this month."""
    return month or max(months, default=f"{dt.date.today():%Y-%m}")


def last_months(month: str, n: int = 6) -> list[str]:
    """The n months ending with month, oldest first: 2026-02 -> 2025-09 .. 2026-02"""
    y, m = map(int, month.split("-"))
    return [f"{y + (m - k - 1) // 12}-{(m - k - 1) % 12 + 1:02d}" for k in range(n - 1, -1, -1)]


def trend(db: Session, month: str) -> list[dict]:
    """Sales and purchases per month for the 6 months to month, as on the tiles; a month with no DCs is zero."""
    months = last_months(month)
    per = {m: sums() for m in months}
    for l, c in dc_lines(db, month_range(months[0])[0], month_period(month)[1]):
        add(per[f"{c.date:%Y-%m}"], figures(l))
    return [{"month": m, "sales": per[m]["sales"], "bought": per[m]["bought"]} for m in months]


@router.get("/ws/{ws}/dashboard")
def ws_dashboard(month: str | None = Month, db: Session = Depends(ws_db)):
    months = dc_months(db)
    month = newest(months, month)
    return {**ws_summary(db, *month_period(month)), "trend": trend(db, month), "month": month,
            "months": sorted(months, reverse=True), "payable": pending_payments(db)["total"]}


@router.get("/dashboard")
def overall_dashboard(month: str | None = Month, _: User = Depends(current_user), db: Session = Depends(get_db)):
    """Canteen, Gat 1 and Gat 2 together; reads only."""
    months = set()
    for ws in WORKSPACES:
        with workspace_session(ws) as w:
            months |= dc_months(w)
    month = newest(months, month)
    start, end = month_period(month)
    parts, by_day, per = {}, sums(), defaultdict(sums)
    for ws in WORKSPACES:
        with workspace_session(ws) as w:
            parts[ws] = ws_summary(w, start, end)
            for t in trend(w, month):
                add(per[t.pop("month")], t)
        for d in parts[ws]["by_day"]:
            by_day[d["date"]] += d["sales"]
    keys = ("sales", "bought", "costed", "cost", "cc", "dc_count", "bills", "cc_pending", "not_invoiced", "receivable")
    total = {k: sum((p[k] for p in parts.values()), ZERO) for k in keys}
    return {**total, "margin": pct(total["costed"] - total["cost"], total["costed"]), "workspaces": parts,
            "by_day": [{"date": d, "sales": v} for d, v in sorted(by_day.items())],
            "split": [s for p in parts.values() for s in p["split"]], "month": month,
            "trend": [{"month": m, **t} for m, t in per.items()], "months": sorted(months, reverse=True), "payable": pending_payments(db)["total"]}


# ---- reports ----

REPORTS: dict[str, tuple] = {}  # key: (group, title, filters, function)


def report(key: str, group: str, title: str, filters: tuple = ()):
    """filters the page shows: jail, category, party; "day" = one date; "wide" = starts at the first month."""
    def register(fn):
        REPORTS[key] = (group, title, filters, fn)
        return fn
    return register


def table(heads: list, rows: list, total_cols=(), note: str | None = None) -> dict:
    total = None
    if total_cols and rows:
        total = ["TOTAL"] + [None] * (len(heads) - 1)
        for i in total_cols:
            total[i] = sum((r[i] or ZERO for r in rows if isinstance(r[i], (Decimal, int)) or r[i] is None), ZERO)
    return {"heads": heads, "rows": rows, "total": total, "note": note}


def in_range(model, start, end, field="date"):
    col = getattr(model, field)
    return col >= start, col <= end


@report("sale", "Transactions", "Sale invoices")
def sale_report(db, ws, start, end, f):
    invs = list(db.scalars(select(SaleInvoice).options(selectinload(SaleInvoice.lines))
                           .where(SaleInvoice.kind == "invoice", *in_range(SaleInvoice, start, end))
                           .order_by(SaleInvoice.date, SaleInvoice.number)))
    received, credited = settled(db, [i.id for i in invs])
    parties, rows = names(db, Party), []
    for i in invs:
        a = amounts(i)
        rows.append([i.date, i.number, parties.get(i.billing_id), a["taxable"], a["gst"], a["total"],
                     received[i.id] + credited[i.id], a["total"] - received[i.id] - credited[i.id]])
    return table(["Date", "Invoice no", "Billed to", "Taxable", "GST", "Total", "Received / credited", "Balance"],
                 rows, (3, 4, 5, 6, 7))


@report("purchase", "Transactions", "Purchase bills")
def purchase_report(db, ws, start, end, f):
    bills = list(db.scalars(select(PurchaseBill).options(selectinload(PurchaseBill.lines))
                            .where(*in_range(PurchaseBill, start, end)).order_by(PurchaseBill.date, PurchaseBill.bill_no)))
    ids = [b.id for b in bills]
    paid, returned, parties, rows = paid_on(db, ids), returned_on(db, ids), names(db, Party), []
    for b in bills:
        t = bill_total(b)
        rows.append([b.date, b.bill_no, parties.get(b.party_id), t, paid[b.id], returned[b.id],
                     t - paid[b.id] - returned[b.id]])
    return table(["Date", "Bill no", "Vendor", "Total", "Paid", "Returned", "Balance"], rows, (3, 4, 5, 6))


def transactions(db: Session, ws: str, start, end) -> dict:
    parties, jails, funds = names(db, Party), names(db, Project, "code"), names(db, Fund)
    rows = []
    for c in db.scalars(select(Challan).options(selectinload(Challan.lines)).where(*in_range(Challan, start, end))):
        rows.append([c.date, "Delivery challan", f"DC{c.number}", jails.get(c.project_id),
                     sum((money(final_qty(l) * l.rate) for l in c.lines), ZERO), None, None])
    for i in db.scalars(select(SaleInvoice).options(selectinload(SaleInvoice.lines))
                        .where(*in_range(SaleInvoice, start, end))):
        rows.append([i.date, "Sale invoice" if i.kind == "invoice" else "Sale return", i.number,
                     parties.get(i.billing_id), amounts(i)["total"], None, None])
    for p in db.scalars(select(PaymentIn).options(selectinload(PaymentIn.lines)).where(*in_range(PaymentIn, start, end))):
        cheque = sum((l.amount - l.tds - l.gst for l in p.lines), ZERO)
        rows.append([p.date, "Payment-in", p.ref_no, parties.get(p.billing_id), cheque, cheque, None])
    for b in db.scalars(select(PurchaseBill).options(selectinload(PurchaseBill.lines))
                        .where(*in_range(PurchaseBill, start, end))):
        rows.append([b.date, "Purchase bill", b.bill_no, parties.get(b.party_id), bill_total(b), None, None])
    for d in db.scalars(select(PurchaseDoc).options(selectinload(PurchaseDoc.lines)).where(*in_range(PurchaseDoc, start, end))):
        rows.append([d.date, "Purchase order" if d.kind == "order" else "Purchase return", d.number,
                     parties.get(d.party_id), doc_total(d), None, None])
    label = {"payment": "Payment-out", "expense": "Expense", "receipt": "Receipt", "transfer": "Transfer"}
    for e in db.scalars(select(Entry).where(*in_range(Entry, start, end), or_(Entry.workspace == ws, Entry.workspace.is_(None)),
                                            or_(Entry.source.is_(None), Entry.source != PAYMENT_IN))):
        who = parties.get(e.party_id) or e.name or funds.get(e.to_fund_id) or ""
        rows.append([e.date, label[e.kind], e.ref_no or e.bill_no, f"{who} · {funds.get(e.fund_id)}", e.amount,
                     e.amount if e.kind == "receipt" else None, e.amount if e.kind in ("payment", "expense") else None])
    rows.sort(key=lambda r: r[0])
    return table(["Date", "Type", "No", "Name", "Amount", "Money in", "Money out"], rows, (5, 6),
                 "Payments and expenses not tagged with a workspace show in every workspace.")


@report("daybook", "Transactions", "Day book", ("day",))
def daybook(db, ws, start, end, f):
    return transactions(db, ws, start, end)


@report("all", "Transactions", "All transactions")
def all_transactions(db, ws, start, end, f):
    return transactions(db, ws, start, end)


@report("pnl", "Transactions", "Profit and loss")
def profit_and_loss(db, ws, start, end, f):
    t = sums()
    for l, _ in dc_lines(db, start, end):
        add(t, figures(l))
    share = returns = ZERO
    for i in db.scalars(select(SaleInvoice).options(selectinload(SaleInvoice.lines)).where(*in_range(SaleInvoice, start, end))):
        a = amounts(i)
        if i.kind == "invoice":
            share += a["taxable"] - a["net"]
        else:
            returns += a["taxable"]
    cc_got = sum(db.scalars(select(CCSettlement.amount).where(*in_range(CCSettlement, start, end))), ZERO)
    by_type, untagged = sums(), ZERO
    for e in db.scalars(select(Entry).where(Entry.kind == "expense", *in_range(Entry, start, end))):
        if e.workspace == ws:
            by_type[e.expense_type or "other"] += e.amount
        elif e.workspace is None:
            untagged += e.amount
    income = t["sales"] - returns - share + cc_got
    gross = income - t["bought"]
    rows = [["Sales: DC final value (GST extra)", t["sales"]], ["Less sale returns (credit notes)", -returns],
            ["Less the billing party's share and the amount returned, on invoices entered", -share],
            ["CC received (settlements)", cc_got], ["Income", income],
            ["Less purchases: delivered qty × purchase rate", -t["bought"]], ["Gross profit", gross]]
    rows += [[f"Less expenses: {k}", -v] for k, v in sorted(by_type.items())]
    rows.append(["Net profit", gross - sum(by_type.values(), ZERO)])
    return table(["", "Amount"], rows, note=f"Sales of {inr(t['sales'] - t['costed'])} have no purchase rate, so their "
                 f"purchase is missing. Expenses not tagged with a workspace ({inr(untagged)}) are not deducted here.")


@report("dc-profit", "Transactions", "Bill-wise profit (per DC)", ("jail", "category"))
def dc_profit(db, ws, start, end, f):
    jails, per = names(db, Project, "code"), {}
    for l, c in dc_lines(db, start, end, f["project_id"], f["category"]):
        add(per.setdefault(c.id, (c, sums()))[1], figures(l))
    rows = [[c.date, f"DC{c.number}", jails.get(c.project_id), c.category, *profit_cols(t)] for c, t in per.values()]
    out = table(["Date", "DC", "Jail", "Type", *PROFIT_HEADS], rows, (4, 5, 6, 8))
    if out["total"]:
        out["total"][7] = pct(out["total"][6], out["total"][4] - out["total"][8])
    return out


@report("cash-flow", "Transactions", "Cash flow")
def cash_flow(db, ws, start, end, f):
    opening, inn, out = balances(db, start - dt.timedelta(days=1)), sums(), sums()
    for e in db.scalars(select(Entry).where(*in_range(Entry, start, end))):
        for fund in {e.fund_id, e.to_fund_id} - {None}:
            v = signed(e, fund) if fund == e.fund_id else e.amount
            (inn if v > 0 else out)[fund] += abs(v)
    rows = [[x.name, opening[x.id], inn[x.id], out[x.id], opening[x.id] + inn[x.id] - out[x.id]]
            for x in db.scalars(select(Fund).order_by(Fund.kind, Fund.name))]
    return table(["Fund", "Opening", "Money in", "Money out", "Closing"], rows, (1, 2, 3, 4),
                 "Both companies' funds; transfers between funds show as money out of one and into the other.")


@report("party-statement", "Party", "Party statement", ("party",))
def party_statement(db, ws, start, end, f):
    if not f["party_id"]:
        raise HTTPException(400, "Pick a party")
    p = load(db, Party, f["party_id"], "party")
    vendor = p.type == "vendor"
    events = []  # (date, workspace, type, no, raises what is owed, lowers it)
    for w in WORKSPACES:
        with workspace_session(w) as s:
            if vendor:
                for b in s.scalars(select(PurchaseBill).options(selectinload(PurchaseBill.lines)).where(PurchaseBill.party_id == p.id)):
                    events.append((b.date, w, "Purchase bill", b.bill_no, bill_total(b), ZERO))
                for d in s.scalars(select(PurchaseDoc).options(selectinload(PurchaseDoc.lines))
                                   .where(PurchaseDoc.party_id == p.id, PurchaseDoc.kind == "return")):
                    events.append((d.date, w, "Purchase return", d.number, ZERO, doc_total(d)))
            else:
                for i in s.scalars(select(SaleInvoice).options(selectinload(SaleInvoice.lines)).where(SaleInvoice.billing_id == p.id)):
                    total = amounts(i)["total"]
                    events.append((i.date, w, "Sale invoice", i.number, total, ZERO) if i.kind == "invoice" else
                                  (i.date, w, "Sale return", i.number, ZERO, total))
                for pay in s.scalars(select(PaymentIn).options(selectinload(PaymentIn.lines)).where(PaymentIn.billing_id == p.id)):
                    events.append((pay.date, w, "Payment-in", pay.ref_no, ZERO, sum((l.amount for l in pay.lines), ZERO)))
    if vendor:
        for e in db.scalars(select(Entry).where(Entry.kind == "payment", Entry.party_id == p.id)):
            events.append((e.date, e.workspace, "Payment-out", e.ref_no, ZERO, e.amount))
    balance = (-p.opening_balance if vendor else p.opening_balance) + \
        sum((up - down for d, *_, up, down in events if d < start), ZERO)
    rows = [[start, None, "Opening balance", None, None, None, balance]]
    for d, w, kind, no, up, down in sorted((e for e in events if start <= e[0] <= end), key=lambda e: e[0]):
        balance += up - down
        rows.append([d, WS_NAME.get(w), kind, no, up or None, down or None, balance])
    heads = ["Date", "Workspace", "Type", "No"] + (["Billed", "Paid / returned", "You owe"] if vendor else
                                                   ["Invoiced", "Received / credited", "They owe"])
    out = table(heads, rows, (4, 5), f"{p.name}: all workspaces.")
    if out["total"]:
        out["total"][6] = balance
    return out


def supplier_lines(db, start, end, f):
    items = {i.id: i for i in db.scalars(select(Item))}
    vendors = names(db, Party)
    return items, [(supplier(l, items, vendors), l) for l, _ in dc_lines(db, start, end, f.get("project_id"), f.get("category"))]


@report("party-pnl", "Party", "Party-wise profit (by supplier)", ("jail", "category"))
def party_pnl(db, ws, start, end, f):
    _, lines = supplier_lines(db, start, end, f)
    per = defaultdict(sums)
    for name, l in lines:
        add(per[name], {**figures(l), "lines": Decimal(1)})
    rows = [[name, t["lines"], t["bought"], *profit_cols(t)] for name, t in sorted(per.items())]
    out = table(["Supplier", "DC lines", "Bought: delivered × purchase rate", *PROFIT_HEADS], rows, (1, 2, 3, 4, 5, 7),
                "Supplier as written on the DC line, else the item's default vendor.")
    if out["total"]:
        out["total"][6] = pct(out["total"][5], out["total"][3] - out["total"][7])
    return out


@report("item-party", "Party", "Item-wise by party", ("jail", "category"))
def item_by_party(db, ws, start, end, f):
    items, lines = supplier_lines(db, start, end, f)
    per = defaultdict(sums)
    for name, l in lines:
        add(per[name, l.item_id], {"delivered_qty": l.delivered, "final_qty": final_qty(l), **figures(l)})
    rows = [[name, items[i].name, items[i].unit, t["delivered_qty"], t["final_qty"], t["bought"], t["sales"]]
            for (name, i), t in sorted(per.items(), key=lambda kv: (kv[0][0], items[kv[0][1]].name))]
    return table(["Supplier", "Item", "Unit", "Delivered qty", "Final qty", "Bought", "Sales"], rows, (5, 6))


@report("item-margin", "Jail", "Margin by item", ("jail", "category"))
def item_margin(db, ws, start, end, f):
    items, per = {i.id: i for i in db.scalars(select(Item))}, defaultdict(sums)
    for l, _ in dc_lines(db, start, end, f["project_id"], f["category"]):
        add(per[l.item_id], {"qty": final_qty(l), **figures(l)})
    rows = [[items[i].name, items[i].unit, t["qty"], *profit_cols(t)] for i, t in sorted(per.items(), key=lambda kv: -kv[1]["sales"])]
    out = table(["Item", "Unit", "Final qty", *PROFIT_HEADS], rows, (3, 4, 5, 7))
    if out["total"]:
        out["total"][6] = pct(out["total"][5], out["total"][3] - out["total"][7])
    return out


@report("cc", "Jail", "CC report (open and settled)", ("jail",))
def cc_report(db, ws, start, end, f):
    jails, items = names(db, Project, "code"), names(db, Item)
    q = select(ChallanLine, Challan).join(Challan, ChallanLine.challan_id == Challan.id).where(
        or_(ChallanLine.cc_qty.is_not(None), ChallanLine.delivered != ChallanLine.accepted), *in_range(Challan, start, end))
    s = select(CCSettlement).where(*in_range(CCSettlement, start, end))
    if f["project_id"]:
        q, s = q.where(Challan.project_id == f["project_id"]), s.where(CCSettlement.project_id == f["project_id"])
    rows = [[c.date, f"DC{c.number}", jails.get(c.project_id), l.category, items.get(l.item_id), l.delivered, l.accepted,
             cc_of(l), l.rate, money(cc_of(l) * l.rate), l.purchase_rate]
            for l, c in db.execute(q.order_by(Challan.date, Challan.number, ChallanLine.position))]
    rows += [[x.date, None, jails.get(x.project_id), None, f"Settled{': ' + x.remark if x.remark else ''}", None, None,
              None, None, -x.amount, None] for x in db.scalars(s.order_by(CCSettlement.date))]
    return table(["Date", "DC", "Jail", "Type", "Item", "Delivered", "Accepted", "CC qty", "Rate", "CC value",
                  "Purchase rate"], rows, (9,),
                 f"Total = CC in these dates less settlements. Outstanding, all dates: {inr(cc_outstanding(db, f['project_id']))}.")


@report("delivered-accepted", "Jail", "Delivered vs accepted", ("jail", "category"))
def delivered_accepted(db, ws, start, end, f):
    items, per = {i.id: i for i in db.scalars(select(Item))}, defaultdict(sums)
    for l, _ in dc_lines(db, start, end, f["project_id"], f["category"]):
        add(per[l.item_id], {"d": l.delivered, "a": l.accepted, "f": final_qty(l), "c": cc_of(l), **figures(l)})
    rows = [[items[i].name, items[i].unit, t["d"], t["a"], t["f"], t["c"], t["delivered"], t["accepted"], t["sales"]]
            for i, t in sorted(per.items(), key=lambda kv: items[kv[0]].name)]
    return table(["Item", "Unit", "Delivered", "Accepted", "Final", "CC qty", "Delivered value", "Accepted value",
                  "Final value"], rows, (6, 7, 8))


@report("vendor-purchase", "Jail", "Vendor-wise purchase", ("jail", "category"))
def vendor_purchase(db, ws, start, end, f):
    _, lines = supplier_lines(db, start, end, f)
    per = defaultdict(sums)
    for name, l in lines:
        add(per[name], {"lines": Decimal(1), "bought": figures(l)["bought"]})
    parties = names(db, Party)
    for b in db.scalars(select(PurchaseBill).options(selectinload(PurchaseBill.lines)).where(*in_range(PurchaseBill, start, end))):
        add(per[(parties.get(b.party_id) or "").upper()], {"bills": Decimal(1), "billed": bill_total(b)})
    rows = [[name, t["lines"], t["bought"], t["bills"], t["billed"]] for name, t in sorted(per.items())]
    return table(["Vendor", "DC lines", "Bought per DCs: delivered × purchase rate", "Bills entered", "Bills total"],
                 rows, (1, 2, 3, 4))


@report("monthly", "Jail", "Monthly summary", ("jail", "category", "wide"))
def monthly(db, ws, start, end, f):
    per = defaultdict(sums)
    dcs = defaultdict(set)
    for l, c in dc_lines(db, start, end, f["project_id"], f["category"]):
        m = f"{c.date:%Y-%m}"
        add(per[m], figures(l))
        dcs[m].add(c.id)
    for i in db.scalars(select(SaleInvoice).options(selectinload(SaleInvoice.lines))
                        .where(SaleInvoice.kind == "invoice", *in_range(SaleInvoice, start, end))):
        per[f"{i.date:%Y-%m}"]["invoiced"] += amounts(i)["taxable"]
    for p in db.scalars(select(PaymentIn).options(selectinload(PaymentIn.lines)).where(*in_range(PaymentIn, start, end))):
        per[f"{p.date:%Y-%m}"]["received"] += sum((l.amount for l in p.lines), ZERO)
    rows = [[dt.datetime.strptime(m, "%Y-%m").strftime("%b %Y"), len(dcs[m]), t["delivered"], t["accepted"], t["sales"],
             t["sales"] - t["accepted"], t["cc"], t["bought"], pct(t["costed"] - t["cost"], t["costed"]),
             t["invoiced"], t["received"]] for m, t in sorted(per.items())]
    return table(["Month", "DCs", "Delivered value", "Accepted value", "Final value (sales)", "Final - accepted",
                  "CC value", "Bought: delivered × purchase rate", "Margin %", "Invoiced", "Received"],
                 rows, (1, 2, 3, 4, 5, 6, 7, 9, 10))


def expenses(db: Session, start, end):
    return list(db.scalars(select(Entry).where(Entry.kind == "expense", *in_range(Entry, start, end))))


EXPENSE_NOTE = "Both companies, every workspace; transport costs included."


@report("expense-type", "Expenses", "Expenses by type")
def expense_type(db, ws, start, end, f):
    per = defaultdict(sums)
    for e in expenses(db, start, end):
        add(per[e.expense_type or "other"], {"n": Decimal(1), "amount": e.amount})
    return table(["Type", "Entries", "Amount"], [[k, t["n"], t["amount"]] for k, t in sorted(per.items())], (1, 2), EXPENSE_NOTE)


@report("expense-person", "Expenses", "Expenses by person")
def expense_person(db, ws, start, end, f):
    per = defaultdict(sums)
    for e in expenses(db, start, end):
        add(per[e.ordered_by or "", e.given_by or "", e.name or ""], {"n": Decimal(1), "amount": e.amount})
    rows = [[*k, t["n"], t["amount"]] for k, t in sorted(per.items())]
    return table(["Ordered by", "Money given by", "Paid to", "Entries", "Amount"], rows, (3, 4), EXPENSE_NOTE)


@report("expense-fund", "Expenses", "Expenses by fund")
def expense_fund(db, ws, start, end, f):
    funds, per = names(db, Fund), defaultdict(sums)
    for e in expenses(db, start, end):
        add(per[funds.get(e.fund_id, "")], {"n": Decimal(1), "amount": e.amount})
    return table(["Fund", "Entries", "Amount"], [[k, t["n"], t["amount"]] for k, t in sorted(per.items())], (1, 2), EXPENSE_NOTE)


@router.get("/ws/{ws}/reports")
def list_reports(_: Session = Depends(ws_db)):
    return [{"key": k, "group": g, "title": t, "filters": list(fl)} for k, (g, t, fl, _) in REPORTS.items()]


@router.get("/ws/{ws}/reports/{key}")
def run_report(key: str, ws: str, start: dt.date | None = None, end: dt.date | None = None, project_id: str | None = None,
               category: str | None = None, party_id: str | None = None, excel: bool = False,
               db: Session = Depends(ws_db)):
    if key not in REPORTS:
        raise HTTPException(404, "No such report")
    _, title, _, fn = REPORTS[key]
    default_start, default_end = month_period(None)
    start, end = start or default_start, end or default_end
    if end < start:
        raise HTTPException(400, "The end date is before the start date")
    out = fn(db, ws, start, end, {"project_id": project_id, "category": category, "party_id": party_id})
    if excel:
        name = f"{title} {WS_NAME[ws]} {start:%d-%m-%Y} to {end:%d-%m-%Y}.xlsx".replace("/", "-")
        return xlsx_response(name, out["heads"], out["rows"] + ([out["total"]] if out["total"] else []))
    return {"title": title, "start": start, "end": end, **out}


# ---- the daily checklist ----

class TickIn(BaseModel):
    day: dt.date
    task: int = Field(ge=1, le=len(CHECKLIST))
    done: bool


def ticks_in(db: Session, month: str) -> dict[str, list[int]]:
    start, after = month_range(month)
    out = defaultdict(list)
    for t in db.scalars(select(ChecklistTick).where(ChecklistTick.day >= start, ChecklistTick.day < after)):
        out[t.day.isoformat()].append(t.task)
    return out


@router.get("/checklist")
def get_checklist(month: str = Query(pattern=r"^\d{4}-\d{2}$"), _: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    return {"tasks": CHECKLIST, "ticks": ticks_in(db, month)}


@router.put("/checklist")
def set_tick(data: TickIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = db.scalar(select(ChecklistTick).where(ChecklistTick.day == data.day, ChecklistTick.task == data.task))
    if data.done and not t:
        db.add(ChecklistTick(day=data.day, task=data.task, user_id=user.id))
    elif not data.done and t:
        db.delete(t)
    commit(db, "tick")
    return {"ok": True}


@router.get("/checklist-export")
def export_checklist(month: str = Query(pattern=r"^\d{4}-\d{2}$"), _: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    start, after = month_range(month)
    days = [start + dt.timedelta(days=n) for n in range((after - start).days)]
    ticks, today = ticks_in(db, month), dt.date.today()
    rows = [[n, task, *("✓" if n in ticks[d.isoformat()] else "missed" if d < today else "" for d in days)]
            for n, task in enumerate(CHECKLIST, 1)]
    return xlsx_response(f"Daily checklist {month}.xlsx", ["No", "Task", *(f"{d:%d}" for d in days)], rows)
