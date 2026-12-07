"""Phase 5: reading a jail's demand order or a vendor's purchase bill with the AI (Groq or Vercel AI Gateway),
so nothing is retyped.
The file goes up first as an attachment (/api/attachments); a read only returns a draft to check, it saves nothing.
Names already confirmed (the jail's way of writing an item, a vendor's name for it) win over the AI's pick."""
import base64
import datetime as dt
import io
import json
import os
import re
from decimal import Decimal
from typing import Literal

import httpx
import pypdfium2 as pdfium
from fastapi import APIRouter, Depends, HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .challans import ws_db
from .history import item_key
from .models import WS_CATEGORIES, Company, Item, OrderItemName, Party, Project
from .money import attachment
from .orders import default_vendors, provider, setting, written_key
from .purchases import mapped_item

router = APIRouter(prefix="/api/ws/{ws}")

PER_CALL = 3  # Groq takes at most 3 images in one request
MAX_PAGES = 12
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
Ws = Literal["canteen", "gat1", "gat2"]


class ReadIn(BaseModel):
    attachment: str | None = Field(None, max_length=100)  # a photo or PDF uploaded to /api/attachments
    text: str | None = Field(None, max_length=20000)  # or the order typed / pasted


# ---- the file as pictures ----

def jpeg(img: Image.Image) -> str:
    img = ImageOps.exif_transpose(img).convert("RGB")  # phone photos come rotated
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def pages(db: Session, name: str) -> list[str]:
    """An attachment's pages as JPEG data URLs; a PDF is drawn page by page (scans have no usable text)."""
    content = attachment(db, name)
    if name.endswith(".pdf"):
        pdf = pdfium.PdfDocument(content)
        try:
            if len(pdf) > MAX_PAGES:
                raise HTTPException(400, f"The PDF has {len(pdf)} pages: read at most {MAX_PAGES} at a time")
            return [jpeg(pdf[n].render(scale=2).to_pil()) for n in range(len(pdf))]
        finally:
            pdf.close()
    try:
        with Image.open(io.BytesIO(content)) as img:
            return [jpeg(img)]
    except OSError:
        raise HTTPException(400, "Could not open the photo: send it as JPG or PNG") from None


# ---- asking the AI ----

def ask(db: Session, prompt: str, images: list[str] = (), text: str | None = None) -> dict:
    name, url, model, env = provider(setting(db, "ai_provider"))
    key = setting(db, "groq_api_key") or os.environ.get(env)
    if not key:
        raise HTTPException(400, f"Add the {name} API key under Settings → Email & AI")
    content = [{"type": "text", "text": prompt + (f"\n\nThe document:\n{text}" if text else "")}]
    content += [{"type": "image_url", "image_url": {"url": u}} for u in images]
    body = {"model": setting(db, "groq_model") or model, "temperature": 0.1,
            "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": content}]}
    try:
        r = httpx.post(url, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=120)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Could not reach {name}: {e}") from None
    if r.status_code == 401:
        raise HTTPException(400, f"{name} refused the API key: check it under Settings → Email & AI")
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            msg = r.text[:300]
        raise HTTPException(502, f"{name}: {msg}")
    reply = re.sub(r"<think>.*?</think>", "", r.json()["choices"][0]["message"]["content"] or "", flags=re.S)
    try:
        return json.loads(reply[reply.index("{"): reply.rindex("}") + 1])
    except ValueError:
        raise HTTPException(502, f"{name}'s answer could not be read: try again") from None


def read_all(db: Session, prompt: str, data: ReadIn) -> list[dict]:
    """One answer per 3 pages."""
    if data.text and data.text.strip():
        return [ask(db, prompt, text=data.text)]
    if not data.attachment:
        raise HTTPException(400, "Attach the photo or PDF, or type the order")
    imgs = pages(db, data.attachment)
    return [ask(db, prompt, imgs[i:i + PER_CALL]) for i in range(0, len(imgs), PER_CALL)]


# ---- reading the answer ----

def number(v) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).translate(DIGITS).replace(",", ""))
    return Decimal(m.group()) if m else None


def day(v) -> dt.date | None:
    s = str(v or "").translate(DIGITS).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def text(v, size: int) -> str | None:
    v = " ".join(str(v).split()) if v is not None else ""
    return v[:size] if v and v.lower() not in ("null", "none") else None


def pick(v, items: list[Item]) -> Item | None:
    """The item the AI named by its number in the list it was given."""
    n = number(v)
    return items[int(n) - 1] if n is not None and 1 <= n <= len(items) else None


def first(replies: list[dict], key: str):
    return next((r[key] for r in replies if r.get(key) not in (None, "", "null")), None)


def ws_items(db: Session, ws: str) -> list[Item]:
    return list(db.scalars(select(Item).where(Item.active, Item.category.in_(WS_CATEGORIES[ws])).order_by(Item.name)))


def numbered(items: list[Item]) -> str:
    return "\n".join(f"{n}. {i.name} ({i.unit}{', ' + i.weight if i.weight else ''})" for n, i in enumerate(items, 1))


# ---- the jail's demand order ----

ORDER_PROMPT = """You read a demand order that a jail in Pune sent to its supplier: a photo, scan or text, often in
Marathi, typed or handwritten. Our items, numbered:
{items}

The jails: {jails}.
Answer with one JSON object and nothing else:
{{"order_no": "the order or letter number as written", "order_date": "YYYY-MM-DD", "jail": "jail code or null",
 "lines": [{{"written": "the item as written on the order", "qty": number, "unit": "as written",
            "item": the number of the matching item in our list or null, "sure": true or false}}]}}
Rules: one line per item row, top to bottom; skip headings, totals, signatures and stamps. Write Marathi digits
(०-९) as 0-9. Match on product, brand and pack size; item is null when nothing in our list fits. sure is false when
the row is hard to read or the match is a guess."""


@router.post("/demand-orders/read")
def read_order(data: ReadIn, ws: Ws, db: Session = Depends(ws_db)):
    items = ws_items(db, ws)
    jails = [p for p in db.scalars(select(Project).where(Project.active)) if ws in p.workspaces.split(",")]
    prompt = ORDER_PROMPT.format(items=numbered(items), jails=", ".join(f"{p.code} = {p.name}" for p in jails))
    replies = read_all(db, prompt, data)
    by_id = {i.id: i for i in db.scalars(select(Item))}
    learnt = {w: i for w, i in db.execute(select(OrderItemName.written, OrderItemName.item_id))
              if i in by_id and by_id[i].category in WS_CATEGORIES[ws]}  # learnt here, not for another workspace
    lines = []
    for r in replies:
        for l in r.get("lines") or []:
            if not isinstance(l, dict):
                continue
            written, qty = text(l.get("written"), 300), number(l.get("qty"))
            item_id = learnt.get(written_key(written)) if written else None
            sure = bool(item_id) and qty is not None
            if not item_id:
                item = pick(l.get("item"), items)
                item_id = item and item.id
                sure = l.get("sure") is True and item is not None and qty is not None
            if written or item_id:
                lines.append({"written": written, "item_id": item_id, "qty": qty or 0, "sure": sure,
                              "unit": by_id[item_id].unit if item_id in by_id else text(l.get("unit"), 10)})
    vendors = default_vendors(db, {l["item_id"] for l in lines if l["item_id"]})
    for l in lines:
        l["vendor_id"] = vendors.get(l["item_id"])
        cat = by_id[l["item_id"]].category if l["item_id"] in by_id else None
        l["category"] = cat if cat in WS_CATEGORIES[ws] else None  # blank: the form's default
    code = str(first(replies, "jail") or "").upper()
    jail = next((p for p in jails if p.code == code), jails[0] if len(jails) == 1 else None)
    kinds = {l["category"] for l in lines if l["category"]}
    order_no = text(str(first(replies, "order_no") or "").translate(DIGITS), 50)  # DCs carry it typed in 0-9
    return {"number": order_no, "order_date": day(first(replies, "order_date")),
            "project_id": jail and jail.id, "attachment": data.attachment, "lines": lines,
            "category": kinds.pop() if len(kinds) == 1 else "mixed" if kinds else WS_CATEGORIES[ws][0]}


# ---- a vendor's purchase bill ----

BILL_PROMPT = """You read a purchase bill (tax invoice) that a vendor gave us: a photo, scan or PDF. The buyer is us,
Raghav Enterprises or Rama Enterprises; the seller is the vendor. Our items, numbered:
{items}

Answer with one JSON object and nothing else:
{{"vendor": "the seller's name", "gstin": "the seller's GSTIN or null", "buyer": "the buyer's name",
 "bill_no": "the invoice number", "date": "YYYY-MM-DD", "round_off": number or 0,
 "lines": [{{"name": "the item as printed", "qty": number, "rate": rate per unit before GST,
            "gst_rate": GST percent (CGST + SGST, or IGST), "item": the number of the matching item in our list or
            null, "sure": true or false}}]}}
Rules: one line per item row; skip totals and tax rows. When a row shows only its amount, rate = taxable amount / qty.
Match on product, brand and pack size; item is null when nothing in our list fits. sure is false when the row is
hard to read or the match is a guess."""


@router.post("/purchase-bills/read")
def read_bill(data: ReadIn, ws: Ws, db: Session = Depends(ws_db)):
    items = ws_items(db, ws)
    replies = read_all(db, BILL_PROMPT.format(items=numbered(items)), data)
    vendors = list(db.scalars(select(Party).where(Party.type == "vendor")))
    gstin = re.sub(r"\W", "", str(first(replies, "gstin") or "")).upper()
    name = text(first(replies, "vendor"), 150)
    vendor = next((v for v in vendors if gstin and (v.gstin or "").upper() == gstin), None) or \
        next((v for v in vendors if name and item_key(v.name) == item_key(name)), None)
    buyer = str(first(replies, "buyer") or "").lower()
    company = next((c for c in db.scalars(select(Company)) if buyer and c.name.split()[0].lower() in buyer), None)
    lines = []
    for r in replies:
        for l in r.get("lines") or []:
            if not isinstance(l, dict) or not text(l.get("name"), 200):
                continue
            vendor_item, qty, rate = text(l.get("name"), 200), number(l.get("qty")), number(l.get("rate"))
            m = vendor and mapped_item(db, vendor.id, vendor_item)
            known = m and db.get(Item, m.item_id)
            if known and known.category not in WS_CATEGORIES[ws]:
                known = None  # learnt for another workspace's item: let the AI pick from this one's
            item = known or pick(l.get("item"), items)
            sure = bool(known) or (l.get("sure") is True and item is not None)
            lines.append({"vendor_item": vendor_item, "item_id": item and item.id, "qty": qty or 0, "rate": rate or 0,
                          "gst_rate": number(l.get("gst_rate")), "sure": sure and qty is not None and rate is not None})
    return {"party_id": vendor and vendor.id, "vendor": name, "gstin": gstin or None, "company_id": company and company.id,
            "bill_no": text(first(replies, "bill_no"), 50), "date": day(first(replies, "date")),
            "round_off": number(first(replies, "round_off")) or 0, "attachment": data.attachment, "lines": lines}
