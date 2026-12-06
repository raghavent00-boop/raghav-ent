"""Phase 1 masters, shared by every workspace and both companies: items with dated rates,
parties (vendors and billing parties), projects (jails) and vendor item-name mapping."""
import hashlib
import io
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import current_user, get_db
from .excel import clean_name, read_rate_sheet, xlsx_response
from .models import Item, ItemRate, Party, Project, VendorItemName

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


# ---- shapes ----

class Clean(BaseModel):
    """Trims text and turns blank optional fields into nulls."""

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    def to_db(self) -> dict:
        return self.model_dump()


class PartyIn(Clean):
    name: str = Field(min_length=1, max_length=150)
    type: Literal["vendor", "billing"]
    gstin: str | None = Field(None, pattern=r"^[0-9A-Za-z]{15}$")
    phone: str | None = Field(None, max_length=30)
    email: str | None = Field(None, max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    address: str | None = None
    state: str | None = Field(None, max_length=50)
    opening_balance: Decimal = Decimal(0)
    credit_days: int | None = Field(None, ge=0, le=365)
    bank_details: str | None = None
    active: bool = True

    def to_db(self):
        d = self.model_dump()
        d["gstin"] = d["gstin"] and d["gstin"].upper()
        return d


class ProjectIn(Clean):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9-]+$")
    workspaces: list[Literal["canteen", "gat1", "gat2"]] = Field(min_length=1)
    address: str | None = None
    sections: str | None = None
    contact_person: str | None = Field(None, max_length=100)
    phone: str | None = Field(None, max_length=30)
    active: bool = True

    def to_db(self):
        return {**self.model_dump(), "code": self.code.upper(), "workspaces": ",".join(self.workspaces)}


class ItemIn(Clean):
    name: str = Field(min_length=1, max_length=200)
    hsn: str | None = Field(None, pattern=r"^\d{4,8}$")
    gst_rate: Decimal = Field(Decimal(0), ge=0, le=100)
    unit: str = Field("NOS", min_length=1, max_length=10)
    category: Literal["dry", "wet", "ration", "vegetable"]
    weight: str | None = Field(None, max_length=30)
    default_vendor_id: str | None = None
    active: bool = True
    # Rate and MRP are not item columns: a change is saved as a dated ItemRate row.
    rate: Decimal | None = Field(None, ge=0)
    mrp: Decimal | None = Field(None, ge=0)
    rate_from: date | None = None  # default today

    def to_db(self):
        d = self.model_dump(exclude={"rate", "mrp", "rate_from"})
        return {**d, "name": clean_name(d["name"]), "unit": d["unit"].upper()}


class RateIn(BaseModel):
    effective_from: date
    rate: Decimal = Field(ge=0)
    mrp: Decimal | None = Field(None, ge=0)


class ItemNameIn(Clean):
    vendor_name: str = Field(min_length=1, max_length=200)
    item_id: str


# ---- helpers ----

def row(obj) -> dict:
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


# ---- Phase 7: saves from a device that may have been offline ----
UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
RecordId = Header(None, alias="X-Record-Id", pattern=UUID)  # made on the device: a save sent twice is kept once
IfMatch = Header(None, alias="If-Match")  # the version an edit started from


def _plain(v):
    return float(v) if isinstance(v, Decimal) else v.isoformat() if isinstance(v, (date, datetime)) else str(v)


def snapshot(obj, lines=None) -> dict:
    """A record as stored, ready for JSON. created_at is left out: it reads back from SQLite without its time zone."""
    def own(o):
        return {k: v for k, v in row(o).items() if k != "created_at"}
    out = own(obj) | ({"lines": [own(l) for l in lines]} if lines is not None else {})
    return json.loads(json.dumps(out, default=_plain))  # Decimal 2800 and 2800.000 both become 2800.0


def version(snap: dict) -> str:
    return hashlib.sha256(json.dumps(snap, sort_keys=True).encode()).hexdigest()[:16]


def check_version(if_match: str | None, snap: dict):
    """An edit made from an older version: 409 with what is stored now, so the device can show both."""
    if if_match and if_match != version(snap):
        raise HTTPException(409, {"message": "Someone changed this after you opened it", "current": snap})


def load(db: Session, model, id: str, what: str):
    obj = db.get(model, id)
    if not obj:
        raise HTTPException(404, f"That {what} no longer exists")
    return obj


def check_unique(db: Session, model, values: dict, what: str, own_id: str | None = None):
    """Clear 409 before the database's own unique error; names compare without case."""
    for col in model.__table__.columns:
        val = values.get(col.name)
        if col.unique and val is not None:
            same = func.lower(col) == val.lower() if isinstance(val, str) else col == val
            if db.scalar(select(model.id).where(same, model.id != own_id)):
                raise HTTPException(409, f"Another {what} already has this {col.name}: {val}")


def commit(db: Session, what: str):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"This {what} is used elsewhere, so it can't be changed or removed")


def crud(path: str, model, schema, what: str, out=row):
    """List, add, edit and remove for a master that needs nothing special."""

    @router.get(f"/{path}", name=f"list_{path}")
    def list_all(db: Session = Depends(get_db)):
        return [out(o) for o in db.scalars(select(model).order_by(model.name))]

    @router.post(f"/{path}", name=f"add_{path}")
    def add(data: schema, db: Session = Depends(get_db)):
        values = data.to_db()
        check_unique(db, model, values, what)
        obj = model(**values)
        db.add(obj)
        commit(db, what)
        return out(obj)

    @router.put(f"/{path}/{{id}}", name=f"edit_{path}")
    def edit(id: str, data: schema, db: Session = Depends(get_db)):
        obj = load(db, model, id, what)
        values = data.to_db()
        check_unique(db, model, values, what, own_id=id)
        for k, v in values.items():
            setattr(obj, k, v)
        commit(db, what)
        return out(obj)

    @router.delete(f"/{path}/{{id}}", name=f"remove_{path}")
    def remove(id: str, db: Session = Depends(get_db)):
        db.delete(load(db, model, id, what))
        commit(db, what)
        return {"ok": True}


# ---- parties and projects ----

def project_out(p: Project) -> dict:
    return {**row(p), "workspaces": p.workspaces.split(",")}


crud("parties", Party, PartyIn, "party")
crud("projects", Project, ProjectIn, "project", out=project_out)


@router.get("/parties-export")
def export_parties(db: Session = Depends(get_db)):
    parties = db.scalars(select(Party).order_by(Party.type.desc(), Party.name))
    return xlsx_response("Parties.xlsx", [
        "Name", "Type", "GSTIN", "Phone", "Email", "Address", "State",
        "Opening balance", "Credit days", "Bank details", "Active",
    ], [[p.name, "Vendor" if p.type == "vendor" else "Billing party", p.gstin, p.phone, p.email,
         p.address, p.state, p.opening_balance, p.credit_days, p.bank_details, p.active]
        for p in parties])


@router.get("/projects-export")
def export_projects(db: Session = Depends(get_db)):
    return xlsx_response("Projects.xlsx", [
        "Name", "Code", "Workspaces", "Address", "Gates / sections", "Contact person", "Phone", "Active",
    ], [[p.name, p.code, p.workspaces, p.address, p.sections, p.contact_person, p.phone, p.active]
        for p in db.scalars(select(Project).order_by(Project.name))])


# ---- vendor item-name mapping ----

@router.get("/parties/{id}/item-names")
def list_item_names(id: str, db: Session = Depends(get_db)):
    q = (select(VendorItemName, Item.name).join(Item, Item.id == VendorItemName.item_id)
         .where(VendorItemName.vendor_id == id).order_by(VendorItemName.vendor_name))
    return [{**row(m), "item_name": name} for m, name in db.execute(q)]


@router.post("/parties/{id}/item-names")
def add_item_name(id: str, data: ItemNameIn, db: Session = Depends(get_db)):
    vendor = load(db, Party, id, "party")
    if vendor.type != "vendor":
        raise HTTPException(400, "Item names can only be mapped for vendors")
    item = load(db, Item, data.item_id, "item")
    taken = db.scalar(select(VendorItemName).where(
        VendorItemName.vendor_id == id, func.lower(VendorItemName.vendor_name) == data.vendor_name.lower()))
    if taken:
        raise HTTPException(409, f"'{data.vendor_name}' is already mapped for this vendor")
    m = VendorItemName(vendor_id=id, vendor_name=data.vendor_name, item_id=item.id)
    db.add(m)
    commit(db, "item name")
    return {**row(m), "item_name": item.name}


@router.delete("/item-names/{id}")
def remove_item_name(id: str, db: Session = Depends(get_db)):
    db.delete(load(db, VendorItemName, id, "item name"))
    commit(db, "item name")
    return {"ok": True}


# ---- items and dated rates ----

def rate_on(db: Session, item_id: str, day: date) -> ItemRate | None:
    """The rate in force on a day: the latest one that started on or before it."""
    return db.scalar(select(ItemRate)
                     .where(ItemRate.item_id == item_id, ItemRate.effective_from <= day)
                     .order_by(ItemRate.effective_from.desc()).limit(1))


def set_rate(db: Session, item_id: str, day: date, rate: Decimal, mrp: Decimal | None) -> bool:
    """Save a rate from `day` onwards; False when that rate is already in force."""
    cur = rate_on(db, item_id, day)
    if cur and cur.rate == rate and cur.mrp == mrp:
        return False
    if cur and cur.effective_from == day:
        cur.rate, cur.mrp = rate, mrp  # same start date: correct it in place
    else:
        db.add(ItemRate(item_id=item_id, effective_from=day, rate=rate, mrp=mrp))
    return True


def items_out(db: Session, items: list[Item], day: date | None = None) -> list[dict]:
    day = day or date.today()
    current: dict[str, ItemRate] = {}
    for r in db.scalars(select(ItemRate).where(ItemRate.effective_from <= day)
                        .order_by(ItemRate.effective_from)):
        current[r.item_id] = r  # later start dates overwrite earlier ones
    vendors = dict(db.execute(select(Party.id, Party.name)).all())
    out = []
    for i in items:
        r = current.get(i.id)
        out.append({**row(i), "rate": r and r.rate, "mrp": r and r.mrp,
                    "rate_from": r and r.effective_from, "default_vendor": vendors.get(i.default_vendor_id)})
    return out


def save_item(db: Session, item: Item | None, data: ItemIn) -> dict:
    values = data.to_db()
    check_unique(db, Item, values, "item", own_id=item and item.id)
    if values["default_vendor_id"]:
        load(db, Party, values["default_vendor_id"], "vendor")
    if item is None:
        item = Item(**values)
        db.add(item)
        db.flush()
    else:
        for k, v in values.items():
            setattr(item, k, v)
    if data.rate is not None:
        set_rate(db, item.id, data.rate_from or date.today(), data.rate, data.mrp)
    commit(db, "item")
    return items_out(db, [item])[0]


@router.get("/items")
def list_items(db: Session = Depends(get_db)):
    return items_out(db, list(db.scalars(select(Item).order_by(Item.name))))


@router.post("/items")
def add_item(data: ItemIn, db: Session = Depends(get_db)):
    return save_item(db, None, data)


@router.put("/items/{id}")
def edit_item(id: str, data: ItemIn, db: Session = Depends(get_db)):
    return save_item(db, load(db, Item, id, "item"), data)


@router.delete("/items/{id}")
def remove_item(id: str, db: Session = Depends(get_db)):
    db.delete(load(db, Item, id, "item"))
    commit(db, "item")
    return {"ok": True}


@router.get("/items/{id}/rates")
def list_rates(id: str, db: Session = Depends(get_db)):
    q = select(ItemRate).where(ItemRate.item_id == id).order_by(ItemRate.effective_from.desc())
    return [row(r) for r in db.scalars(q)]


@router.post("/items/{id}/rates")
def add_rate(id: str, data: RateIn, db: Session = Depends(get_db)):
    load(db, Item, id, "item")
    set_rate(db, id, data.effective_from, data.rate, data.mrp)
    commit(db, "rate")
    return list_rates(id, db)


@router.delete("/item-rates/{id}")
def remove_rate(id: str, db: Session = Depends(get_db)):
    db.delete(load(db, ItemRate, id, "rate"))
    commit(db, "rate")
    return {"ok": True}


@router.get("/items-export")
def export_items(db: Session = Depends(get_db)):
    items = items_out(db, list(db.scalars(select(Item).order_by(Item.name))))
    return xlsx_response("Items.xlsx", [
        "Item", "HSN", "GST %", "Unit", "Category", "Rate", "MRP", "Rate from",
        "Default vendor", "Weight", "Active",
    ], [[i["name"], i["hsn"], i["gst_rate"], i["unit"], i["category"], i["rate"], i["mrp"],
         i["rate_from"], i["default_vendor"], i["weight"], i["active"]] for i in items])


@router.post("/items/import-rate-sheet")
def import_rate_sheet(file: UploadFile = File(...), effective_from: date = Form(...),
                      db: Session = Depends(get_db)):
    """Add or update every item on the NCCF rate sheet, with its rate from `effective_from`."""
    data = file.file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "File is larger than 10 MB")
    try:
        rows, skipped = read_rate_sheet(io.BytesIO(data))
    except ValueError as e:
        raise HTTPException(400, str(e))

    items = {i.name: i for i in db.scalars(select(Item))}
    vendors = {p.name.lower(): p for p in db.scalars(select(Party).where(Party.type == "vendor"))}
    added = updated = rates = 0
    for r in rows:
        item = items.get(r["name"])
        if item is None:
            # A first guess the user can edit: meat, fish, dairy and vegetables go to the wet canteen.
            wet = (r["hsn"] or "")[:2] in ("02", "03", "04", "07")
            item = Item(name=r["name"], hsn=r["hsn"], gst_rate=r["gst_rate"], unit=r["unit"],
                        category="wet" if wet else "dry")
            db.add(item)
            db.flush()
            items[item.name] = item
            added += 1
        elif (item.hsn, item.gst_rate, item.unit) != (r["hsn"], r["gst_rate"], r["unit"]):
            item.hsn, item.gst_rate, item.unit = r["hsn"], r["gst_rate"], r["unit"]
            updated += 1
        if r["vendor"] and not item.default_vendor_id:
            vendor = vendors.get(r["vendor"].lower())
            if vendor is None:
                vendor = vendors[r["vendor"].lower()] = Party(name=r["vendor"], type="vendor")
                db.add(vendor)
                db.flush()
            item.default_vendor_id = vendor.id
        cur = rate_on(db, item.id, effective_from)
        rates += set_rate(db, item.id, effective_from, r["rate"], cur and cur.mrp)
    commit(db, "item")
    return {"rows": len(rows), "added": added, "updated": updated, "rates": rates, "skipped": skipped}
