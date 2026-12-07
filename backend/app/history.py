"""Loads an old monthly workbook (e.g. SEP-2026.xlsx): each delivery sheet (YCJ DRY CANTEEN,
YCJ RATION, YCJ GAT NO.2 ...) becomes challans in its workspace, and the settled amount under
the CC sheet's total becomes a CC settlement. Items missing from the item list are added.
PAYMENTSHEET (Raghav's and Rama's bank ledgers) and DAILY EXPENSE (petty cash) become fund entries."""
import calendar
import datetime as dt
import io
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

import openpyxl
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import or_, select

from .auth import current_user
from .challans import by_name
from .db import WORKSPACES, SessionLocal, new_id, now, workspace_session
from .excel import clean_name
from .masters import rate_on, set_rate, ws_items, ws_name
from .models import CCSettlement, Challan, ChallanLine, Company, Entry, Fund, Item, Party, Project, User

router = APIRouter(prefix="/api")

SHEETS = {"DRY CANTEEN": ("canteen", "dry"), "WET CANTEEN": ("canteen", "wet"),
          "RATION": ("gat1", "ration"), "GAT NO.2": ("gat2", "vegetable")}
COLUMNS = {  # field: header names on the sheets, first one found wins
    "date": ("DATE", "DEL DATE", "DELV DATE"),
    "dc_no": ("DC NO",),
    "order_date": ("ORDER DATE",),
    "item": ("ITEM", "SUPPLIED ITEM"),
    "delivered": ("DELVD QTY", "QTY (KG)"),
    "accepted": ("ACPTD QTY",),
    "final": ("FINAL QTY", "ADMIN FINAL QTY"),
    "adjusted": ("ADJ QTY", "ADJ"),
    "rate": ("RATE",),
    # wet canteen: OG PURCHASE RATE is the vendor's; its PURCHASE RATE column is 82% of the rate
    "purchase_rate": ("OG PURCHASE RATE", "PURCHASE RATE"),
    "supplier": ("SUPPLIER NAME",),
    "supplier_invoice": ("SUPPLIER INV NO",),
    "demanded_item": ("DEMANDED ITEM",),
    "demanded_qty": ("QTY",),
    "remark": ("REMARK",),
}
TEXT = ("supplier", "supplier_invoice", "demanded_item", "remark")
ALIASES = {"CHAHAPATTI": "CHAIPATTI", "MOHARI": "MOHRI", "SHENDANE": "SHENGDANE"}  # spellings seen on the sheets


def item_key(name: str) -> str:
    key = clean_name(name).replace(" ", "")  # "TOOR DAL" and "TOORDAL" are one item
    return ALIASES.get(key, key)


def num(v) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return Decimal(str(round(v, 3)))
    try:
        return Decimal(str(v).strip())
    except InvalidOperation:
        return None  # "-" and other placeholders


def text(v) -> str | None:
    if isinstance(v, float) and v.is_integer():
        v = int(v)  # invoice numbers typed as numbers
    v = " ".join(str(v).split()) if v is not None else ""
    return v if v and v != "-" else None


def header_columns(rows) -> tuple[int, dict]:
    for h, r in enumerate(rows):
        heads = [str(c).strip().upper() if c is not None else "" for c in r]
        if "ITEM" in heads or "SUPPLIED ITEM" in heads:
            found = {f: next((n for n in names if n in heads), None) for f, names in COLUMNS.items()}
            return h, {f: heads.index(n) for f, n in found.items() if n}  # index: first column of that name
    return -1, {}


def read_sheet(rows) -> tuple[list[dict], list[str]]:
    """Deliveries on a sheet. YCJ sheets date only a delivery's first row (several deliveries can
    share a day); sheets that date every row (YOJ, ration) get one delivery per run of equal dates.
    A whole number in DC NO on a delivery's first row is its DC number (only Oct has them)."""
    h, cols = header_columns(rows)
    if h < 0:
        return [], ["no ITEM header row"]
    cell = lambda r, f: r[cols[f]] if f in cols and cols[f] < len(r) else None  # noqa: E731
    named = [r for r in rows[h + 1:] if text(cell(r, "item")) not in (None, "TOTAL")]
    every_row_dated = all(isinstance(cell(r, "date"), dt.datetime) for r in named)
    groups, notes = [], []
    for n, r in enumerate(rows[h + 1:], h + 2):
        get = lambda f: cell(r, f)  # noqa: E731
        day = get("date")
        if isinstance(day, dt.datetime) and not (every_row_dated and groups and groups[-1]["date"] == day.date()):
            od, dc = get("order_date"), get("dc_no")
            groups.append({"row": n, "date": get("date").date(), "lines": [],
                           "order_date": od.date() if isinstance(od, dt.datetime) else None,
                           "number": int(dc) if isinstance(dc, (int, float)) and dc == int(dc) and dc > 0 else None})
        name = text(get("item"))
        if not name or name.upper() == "TOTAL":
            continue
        if not groups:
            notes.append(f"row {n} {name}: no date above it")
            continue
        qty = {f: num(get(f)) for f in ("delivered", "accepted", "final")}
        if all(v is None for v in qty.values()):
            notes.append(f"row {n} {name}: no quantity")
            continue
        line = {"row": n, "name": name, **{f: num(get(f)) for f in ("rate", "purchase_rate", "demanded_qty", "adjusted")},
                **{f: text(get(f)) for f in TEXT}}
        delivered = qty["delivered"] or Decimal(0)
        accepted = delivered if qty["accepted"] is None else qty["accepted"]
        line.update(delivered=delivered, accepted=accepted, final=qty["final"])
        groups[-1]["lines"].append(line)
    groups = [g for g in groups if g["lines"]]
    if groups:  # a date outside the sheet's month is most likely a typing slip
        month = Counter(g["date"].replace(day=1) for g in groups).most_common(1)[0][0]
        notes += [f"row {g['row']}: dated {g['date']:%d/%m/%Y}, outside {month:%b %Y}; loaded as dated, check it"
                    for g in groups if g["date"].replace(day=1) != month]
    return groups, notes


def cc_settled(rows) -> tuple[Decimal, dt.date] | None:
    """Under the CC sheet's CC SALES total the sheets give the amount settled, then the balance."""
    h = next((i for i, r in enumerate(rows) if any(str(c).strip().upper() == "CC SALES" for c in r if c)), None)
    if h is None:
        return None
    col = [str(c).strip().upper() if c else "" for c in rows[h]].index("CC SALES")
    days = [r[0].date() for r in rows[h + 1:] if r and isinstance(r[0], dt.datetime)]
    figures = [num(r[col]) for r in rows[h + 1:] if col < len(r) and not text(r[2] if len(r) > 2 else None)]
    figures = [f for f in figures if f is not None]
    for total, paid, left in zip(figures, figures[1:], figures[2:]):
        if paid and abs(total - paid - left) < 1 and days:
            last = max(days)
            return paid, last.replace(day=calendar.monthrange(last.year, last.month)[1])
    return None


def import_workbook(content: bytes, file_name: str, user_id: str | None) -> dict:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:  # openpyxl raises many kinds for a file that is not a workbook
        raise ValueError("This file is not an Excel workbook (.xlsx)") from e
    sheets = {name: [tuple(r) for r in wb[name].iter_rows(values_only=True)] for name in wb.sheetnames}
    out = {"sheets": [], "items_added": [], "settlements": []}
    for ws in WORKSPACES:
        with workspace_session(ws) as db:
            db.info["user_id"] = user_id
            load_workspace(db, ws, sheets, file_name, out)
            db.commit()
    out["money"] = load_money(sheets, file_name, user_id)
    return out


def load_workspace(db, ws: str, sheets: dict, file_name: str, out: dict):
    jails = {p.code.upper(): p for p in db.scalars(select(Project))}
    items = {item_key(i.name): i for i in ws_items(db).values()}
    others = {item_key(i.name): i for i in db.scalars(select(Item))}  # names are unique across workspaces
    company = by_name(db, Company, "Raghav Enterprises", "company")
    billing = by_name(db, Party, "NCCF", "billing party")
    found = []  # (date, sheet order, group, jail, category)
    for order, (name, rows) in enumerate(sheets.items()):
        code, _, kind = name.strip().upper().partition(" ")
        if SHEETS.get(kind, (None,))[0] != ws:
            continue
        category = SHEETS[kind][1]
        report = {"sheet": name, "workspace": ws, "challans": 0, "lines": 0, "notes": []}
        out["sheets"].append(report)
        jail = jails.get(code)
        if not jail:
            report["notes"].append(f"not loaded: no jail with code {code}")
            continue
        groups, report["notes"] = read_sheet(rows)
        if groups and db.scalar(select(Challan.id).where(Challan.project_id == jail.id, Challan.category == category,
                                                         Challan.remark == f"Loaded from {file_name}").limit(1)):
            report["notes"] = [f"not loaded: already loaded from {file_name}"]
            continue
        found += [(g["date"], order, g, jail, category, report) for g in groups]

    used = set(db.scalars(select(Challan.number)))
    next_no = max(used | {f[2]["number"] for f in found if f[2]["number"]}, default=0)
    for day, _, g, jail, category, report in sorted(found, key=lambda f: (f[0], f[1])):
        lines = []
        for ln in g["lines"]:
            item = items.get(item_key(ln["name"]))
            if not item and item_key(ln["name"]) in others:
                other = others[item_key(ln["name"])]
                report["notes"].append(f"row {ln['row']} {ln['name']}: not loaded, {other.name} is a "
                                       f"{ws_name(other.category)} item; add this one under another name")
                continue
            if not item:
                item = items[item_key(ln["name"])] = Item(
                    name=clean_name(ln["name"]), category=category, gst_rate=0,
                    unit="KG" if category in ("ration", "vegetable") else "NOS")
                db.add(item)
                db.flush()
                out["items_added"].append(item.name)
            rate, current = ln["rate"], rate_on(db, item.id, day)
            if rate is not None and (category in ("ration", "vegetable") or not current):
                set_rate(db, item.id, day, rate, None)  # no rate sheet for these: the sheets are the rates
            if rate is None:
                if not current:
                    report["notes"].append(f"row {ln['row']} {ln['name']}: not loaded, no rate")
                    continue
                rate = current.rate
            lines.append(ChallanLine(
                position=len(lines) + 1, item_id=item.id, category=category, rate=rate, gst_rate=item.gst_rate,
                **{k: ln[k] for k in ("delivered", "accepted", "final", "purchase_rate", "demanded_qty", "adjusted", *TEXT)}))
        if not lines:
            continue
        number = g["number"]
        if not number or number in used:
            if number:
                report["notes"].append(f"row {g['row']}: DC {number} already exists; loaded as DC {next_no + 1}")
            next_no += 1
            number = next_no
        used.add(number)
        db.add(Challan(number=number, date=day, order_date=g["order_date"], project_id=jail.id, category=category,
                       company_id=company.id, billing_id=billing.id, remark=f"Loaded from {file_name}", lines=lines))
        report["challans"] += 1
        report["lines"] += len(lines)

    cc = next((rows for name, rows in sheets.items() if name.strip().upper() == "CC"), None)
    settled = cc and ws == "canteen" and cc_settled(cc)
    if settled:
        amount, day = settled
        title = str(cc[0][0] or "").upper() if cc and cc[0] else ""
        jail = next((p for p in jails.values() if p.name.upper() in title), None)
        if jail and not db.scalar(select(CCSettlement.id).where(
                CCSettlement.project_id == jail.id, CCSettlement.date == day, CCSettlement.amount == amount)):
            db.add(CCSettlement(project_id=jail.id, date=day, amount=amount, remark=f"Settled, from {file_name} CC sheet"))
            out["settlements"].append({"jail": jail.code, "date": day, "amount": amount})


# ---- money sheets ----

PAY_COLS = {  # payment sheet field: header names; the second DATE in a ledger is the bill's date
    "no": ("SR NO",), "date": ("DATE",), "to": ("PAYMENT TO",), "out": ("AMOUNT",),
    "in": ("DEPOSITE AMOUNT", "DEPOSIT AMOUNT"), "mode": ("TRANSC TYPE", "TRANS TYPE"), "ref": ("UTR NO",),
    "from": ("FROM",), "against": ("AGAINST",), "bill_no": ("INV NO",), "remark": ("REMARKS", "REMARK"),
}
EXP_COLS = {"date": "DATE", "name": "NAME", "in": "CREDIT", "out": "DEBIT", "remark": "REMARK"}
TYPE_WORDS = {  # expense type from words in a petty cash row
    "transport": {"TRANSPORT", "CROSSING", "TEMPO", "RICKSHAW"}, "hamali": {"HAMALI"}, "porter": {"PORTER"},
    "diesel": {"DIESEL", "PETROL"}, "courier": {"COURIER"},
    "stationery": {"XEROX", "PRINT", "STATIONERY", "STATIONARY", "FILE", "PEN", "RIM", "ENVELOPE", "STICKER"},
}


def company_of(name) -> str | None:
    """Raghav Enterprises / Rama Enterprises as the sheets write them (RAGHAV ENTP, RAMA ENTERPRSIES)."""
    n = clean_name(name or "")
    return "Raghav Enterprises" if n.startswith("RAGHAV ENT") else "Rama Enterprises" if n.startswith("RAMA ENT") else None


def day_of(v) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(str(v).strip(), fmt).date()
        except ValueError:
            pass
    return None


def expense_type(*texts) -> str:
    words = set(re.findall(r"[A-Z]+", " ".join(t for t in texts if t).upper()))
    return next((t for t, keys in TYPE_WORDS.items() if words & keys), "other")


class MoneyLoad:
    """One workbook's money sheets into fund entries. The same money often shows twice: a transfer
    on both companies' ledgers, a petty cash top-up as the bank's payment and as petty cash's credit,
    a payment repeated on next month's sheet. Such a row is paired with the entry already there."""

    def __init__(self, db, file_name: str):
        self.db, self.source = db, f"Loaded from {file_name}"
        funds = list(db.scalars(select(Fund)))
        companies = dict(db.execute(select(Company.name, Company.id)).all())
        self.bank = {n: next((f for f in funds if f.kind == "bank" and f.company_id == cid), None)
                     for n, cid in companies.items()}
        self.petty = next((f for f in funds if f.kind == "cash"), None)
        self.vendors = {clean_name(p.name): p.id for p in db.scalars(select(Party).where(Party.type == "vendor"))}
        self.paired: set[str] = set()
        self.reports = []
        self.clock = now()

    def twin(self, mine: set, *where) -> bool:
        e = next((e for e in self.db.scalars(select(Entry).where(*where))
                  if e.id not in self.paired and e.id not in mine), None)
        if e:
            self.paired.add(e.id)
        return e is not None

    def add(self, mine: set, rep: dict, **values):
        self.clock += dt.timedelta(microseconds=1)  # keeps the sheet's order within a day
        e = Entry(id=new_id(), source=self.source, created_at=self.clock, **values)
        self.db.add(e)
        mine.add(e.id)
        rep["entries"] += 1

    def report(self, sheet: str, fund: Fund) -> dict:
        rep = {"sheet": sheet, "fund": fund.name, "entries": 0, "paired": 0, "notes": [], "days": [],
               "opening": None, "sheet_balance": None, "_fund": fund}
        self.reports.append(rep)
        return rep

    def ledger(self, rows, company: str, cols: dict, first: int):
        fund = self.bank.get(company)
        other = "Rama Enterprises" if company == "Raghav Enterprises" else "Raghav Enterprises"
        if not fund or not self.bank.get(other):
            return
        rep, mine, to_other = self.report(f"PAYMENTSHEET {company}", fund), set(), self.bank[other]
        for n, r in enumerate(rows[first:], first + 1):
            get = lambda f: r[cols[f]] if f in cols and cols[f] < len(r) else None  # noqa: E731
            to = text(get("to"))
            if (text(get("no")) or "").upper() == "BALANCE":
                rep["sheet_balance"] = num(get("out"))
                continue
            if (to or "").upper() == "OPENING BALANCE":
                rep["opening"] = num(get("in")) or num(get("out"))
                continue
            day, paid, got = day_of(get("date")), num(get("out")), num(get("in"))
            if not day or not (paid or got):
                if day and to:
                    rep["notes"].append(f"row {n} {to}: no amount")
                continue
            rep["days"].append(day)
            ref, against, remark = text(get("ref")), text(get("against")), text(get("remark"))
            base = dict(date=day, mode=text(get("mode")), ref_no=ref, against=against, bill_no=text(get("bill_no")),
                        bill_date=day_of(get("bill_date")), remark=remark)
            if got:
                frm = text(get("from"))
                src = frm if frm and company_of(frm) != company else to
                if company_of(src) == other:
                    if self.twin(mine, Entry.kind == "transfer", Entry.fund_id == to_other.id, Entry.to_fund_id == fund.id,
                                 Entry.date == day, Entry.amount == got):
                        rep["paired"] += 1
                    else:
                        self.add(mine, rep, kind="transfer", fund_id=to_other.id, to_fund_id=fund.id, amount=got,
                                 name=src, **base)
                else:
                    self.add(mine, rep, kind="receipt", fund_id=fund.id, amount=got, name=src, **base)
                continue
            if ref and self.twin(mine, Entry.fund_id == fund.id, Entry.date == day, Entry.amount == paid,
                                 Entry.ref_no == ref, Entry.source != self.source):
                rep["notes"].append(f"row {n} {to}: already loaded from another month's sheet (same UTR)")
                continue
            what = f"{against or ''} {remark or ''} {base['mode'] or ''}".upper()
            if company_of(to) == other:
                if self.twin(mine, Entry.kind == "transfer", Entry.fund_id == fund.id, Entry.to_fund_id == to_other.id,
                             Entry.date == day, Entry.amount == paid):
                    rep["paired"] += 1
                else:
                    self.add(mine, rep, kind="transfer", fund_id=fund.id, to_fund_id=to_other.id, amount=paid, name=to, **base)
            elif "PETTY CASH" in what and self.petty:
                self.add(mine, rep, kind="transfer", fund_id=fund.id, to_fund_id=self.petty.id, amount=paid, name=to, **base)
            elif "CHARGES" in what:
                self.add(mine, rep, kind="expense", expense_type="other", fund_id=fund.id, amount=paid, name=to, **base)
            else:
                self.add(mine, rep, kind="payment", fund_id=fund.id, amount=paid, name=to,
                         party_id=self.vendors.get(clean_name(to or "")), **base)

    def petty_cash(self, rows):
        h = next((i for i, r in enumerate(rows[:6]) if any(str(c).strip().upper() == "NAME" for c in r if c)), None)
        if h is None or not self.petty:
            return
        heads = [str(c).strip().upper() if c else "" for c in rows[h]]
        cols = {f: heads.index(name) for f, name in EXP_COLS.items() if name in heads}  # the left-hand table
        rep, mine, day = self.report("DAILY EXPENSE", self.petty), set(), None
        for n, r in enumerate(rows[h + 1:], h + 2):
            get = lambda f: r[cols[f]] if f in cols and cols[f] < len(r) else None  # noqa: E731
            day = day_of(get("date")) or day
            name = text(get("name"))
            if not name or name.upper() == "TOTAL":
                continue
            if name.upper() in ("OPENING BAL", "BAL"):
                rep["opening" if name.upper() == "OPENING BAL" else "sheet_balance"] = num(get("in"))
                continue
            got, spent, remark = num(get("in")), num(get("out")), text(get("remark"))
            if not day or not (got or spent):
                rep["notes"].append(f"row {n} {name}: " + ("no date above it" if not day else "no amount"))
                continue
            rep["days"].append(day)
            if got:
                if self.twin(mine, Entry.kind == "transfer", Entry.to_fund_id == self.petty.id, Entry.date == day,
                             Entry.amount == got):
                    rep["paired"] += 1  # the bank's petty cash payment, already loaded
                else:
                    self.add(mine, rep, kind="receipt", fund_id=self.petty.id, date=day, amount=got, name=name, remark=remark)
            if spent:
                to = re.sub(r"^TO\s+", "", name, flags=re.I)
                self.add(mine, rep, kind="expense", fund_id=self.petty.id, date=day, amount=spent, name=to,
                         against=remark, expense_type=expense_type(to, remark))

    def check(self):
        """Opening balances from the first month loaded; then each sheet's balance against ours."""
        from .money import balances

        self.db.flush()
        for rep in self.reports:
            if rep["days"]:
                rep["month"] = Counter(d.replace(day=1) for d in rep["days"]).most_common(1)[0][0]
        for rep in self.reports:
            fund, start = rep["_fund"], rep.get("month")
            if start and rep["opening"] is not None and fund.opening_date is None and not self.db.scalar(
                    select(Entry.id).where(or_(Entry.fund_id == fund.id, Entry.to_fund_id == fund.id),
                                           Entry.date < start).limit(1)):
                fund.opening_balance, fund.opening_date = rep["opening"], start
                rep["notes"].append(f"{fund.name}: opening balance {rep['opening']} on {start:%d/%m/%Y}")
        self.db.flush()
        for rep in self.reports:
            start, fund = rep.pop("month", None), rep.pop("_fund")
            days = rep.pop("days")
            if not start:
                continue
            end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
            before = balances(self.db, start - dt.timedelta(days=1))[fund.id]
            if rep["opening"] is not None and abs(before - rep["opening"]) >= Decimal("0.01"):
                rep["notes"].append(f"opening balance on the sheet is {rep['opening']}, the entries give {before}")
            rep["balance"] = balances(self.db, end)[fund.id]
            if rep["sheet_balance"] is not None and abs(rep["balance"] - rep["sheet_balance"]) >= Decimal("0.01"):
                rep["notes"].append(f"balance on the sheet is {rep['sheet_balance']}, the entries give {rep['balance']}")
            rep["notes"] += [f"row dated {d:%d/%m/%Y} is outside {start:%b %Y}" for d in days if d.replace(day=1) != start]


def ledgers(rows) -> list[tuple[str, dict, int]]:
    """The payment sheet has one ledger per company side by side: (company, field columns, first row)."""
    t = next((i for i, r in enumerate(rows[:5]) if any("PAYMENT" in str(c or "").upper() for c in r)), None)
    if t is None or t + 1 >= len(rows):
        return []
    starts = [(j, company_of(c)) for j, c in enumerate(rows[t]) if c and "PAYMENT" in str(c).upper() and company_of(c)]
    heads = [str(c).strip().upper() if c else "" for c in rows[t + 1]]
    out = []
    for k, (start, company) in enumerate(starts):
        cols = {}
        for j in range(start, starts[k + 1][0] if k + 1 < len(starts) else len(heads)):
            f = next((f for f, names in PAY_COLS.items() if heads[j] in names), None)
            if f == "date" and "date" in cols:
                f = "bill_date"
            if f and f not in cols:
                cols[f] = j
        out.append((company, cols, t + 2))
    return out


def load_money(sheets: dict, file_name: str, user_id: str | None) -> list[dict]:
    named = {n.strip().upper(): rows for n, rows in sheets.items()}
    if "PAYMENTSHEET" not in named and "DAILY EXPENSE" not in named:
        return []
    with SessionLocal() as db:
        db.info["user_id"] = user_id
        if db.scalar(select(Entry.id).where(Entry.source == f"Loaded from {file_name}").limit(1)):
            return [{"sheet": "PAYMENTSHEET, DAILY EXPENSE", "fund": "", "entries": 0, "paired": 0,
                     "notes": [f"not loaded: already loaded from {file_name}"]}]
        m = MoneyLoad(db, file_name)
        for company, cols, first in ledgers(named.get("PAYMENTSHEET", [])):
            m.ledger(named["PAYMENTSHEET"], company, cols, first)
        m.petty_cash(named.get("DAILY EXPENSE", []))
        m.check()
        db.commit()
        return m.reports


@router.post("/import/challan-workbook")
def import_challan_workbook(file: UploadFile = File(...), user: User = Depends(current_user)):
    content = file.file.read(20 * 1024 * 1024 + 1)
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(400, "The file is over 20 MB")
    try:
        return import_workbook(content, file.filename or "workbook", user.id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
