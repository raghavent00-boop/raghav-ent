"""Tables in global.db, shared by all workspaces and both companies, then (Phase 2 onwards)
the workspace tables that exist once in each of canteen.db, gat1.db and gat2.db."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, IdMixin, now

ROLES = ("owner", "accounts", "staff")


class User(IdMixin, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))  # one of ROLES
    password_hash: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=now)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(default=now)


class Company(IdMixin, Base):
    """Raghav Enterprises and Rama Enterprises, for the company switcher."""

    __tablename__ = "companies"
    name: Mapped[str] = mapped_column(String(100), unique=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(default=now)
    user_id: Mapped[str | None] = mapped_column(String(36))
    workspace: Mapped[str | None] = mapped_column(String(20))
    table_name: Mapped[str] = mapped_column(String(50))
    record_id: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(10))  # create | update | delete
    old: Mapped[str | None] = mapped_column(Text)  # JSON of changed columns before
    new: Mapped[str | None] = mapped_column(Text)  # JSON of changed columns after


# ---- Phase 1 masters ----

CATEGORIES = ("dry", "wet", "ration", "vegetable")
PARTY_TYPES = ("vendor", "billing")  # billing = NCCF, M.P. Bhutada
Money = Numeric(14, 3)  # 3 places: vendor purchase rates like 167.666


class Party(IdMixin, Base):
    __tablename__ = "parties"
    name: Mapped[str] = mapped_column(String(150), unique=True)
    type: Mapped[str] = mapped_column(String(10))  # one of PARTY_TYPES
    gstin: Mapped[str | None] = mapped_column(String(15))
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(120))  # demand-order emails go here
    address: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str | None] = mapped_column(String(50))
    opening_balance: Mapped[Decimal] = mapped_column(Money, default=0)  # + they owe you, - you owe them
    credit_days: Mapped[int | None]
    bank_details: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=now)
    item_names: Mapped[list["VendorItemName"]] = relationship(cascade="all, delete-orphan")


class Item(IdMixin, Base):
    __tablename__ = "items"
    name: Mapped[str] = mapped_column(String(200), unique=True)  # stored upper-case, as on the rate sheet
    hsn: Mapped[str | None] = mapped_column(String(8))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)  # percent: 5 = 5%
    unit: Mapped[str] = mapped_column(String(10), default="NOS")
    category: Mapped[str] = mapped_column(String(10))  # one of CATEGORIES
    weight: Mapped[str | None] = mapped_column(String(30))
    default_vendor_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id", ondelete="SET NULL"))
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=now)
    # Set when its tender rate changes (not its first rate); cleared when the owner marks it checked.
    rate_changed_at: Mapped[datetime | None]
    rate_was: Mapped[Decimal | None] = mapped_column(Money)  # the rate before that change
    rate_changed_from: Mapped[date | None]  # the changed rate's start date
    # ORM cascades (not only the database's) so each removed rate is also in the audit log.
    rates: Mapped[list["ItemRate"]] = relationship(cascade="all, delete-orphan")
    vendor_names: Mapped[list["VendorItemName"]] = relationship(cascade="all, delete-orphan")


class ItemRate(IdMixin, Base):
    """Tender rate and MRP from a date onwards. The rate on a day = the latest row on or before it."""

    __tablename__ = "item_rates"
    __table_args__ = (UniqueConstraint("item_id", "effective_from"),)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))
    effective_from: Mapped[date]
    rate: Mapped[Decimal] = mapped_column(Money)
    mrp: Mapped[Decimal | None] = mapped_column(Money)


class VendorItemName(IdMixin, Base):
    """A vendor's own name for one of your items, e.g. Shivleela's "Chikki 40g"."""

    __tablename__ = "vendor_item_names"
    __table_args__ = (UniqueConstraint("vendor_id", "vendor_name"),)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("parties.id", ondelete="CASCADE"))
    vendor_name: Mapped[str] = mapped_column(String(200))
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))


class Project(IdMixin, Base):
    """A jail that sends demand orders."""

    __tablename__ = "projects"
    name: Mapped[str] = mapped_column(String(150), unique=True)
    code: Mapped[str] = mapped_column(String(10), unique=True)  # YCJ, YOJ
    workspaces: Mapped[str] = mapped_column(String(50))  # comma list: "canteen,gat1,gat2"
    address: Mapped[str | None] = mapped_column(Text)
    sections: Mapped[str | None] = mapped_column(Text)  # gates or sections
    contact_person: Mapped[str | None] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(30))
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=now)


# ---- Phase 2: workspace tables ----
# Schema "ws" is a placeholder that each request maps to canteen, gat1 or gat2
# (schema_translate_map), so one class serves all three files. Ids of global rows (items,
# projects, companies, parties) are plain columns: SQLite has no foreign keys across files.

WS = {"schema": "ws"}
WS_CATEGORIES = {"canteen": ("dry", "wet"), "gat1": ("ration",), "gat2": ("vegetable",)}


class Challan(IdMixin, Base):
    """One delivery to a jail. Prints as one full-value challan of the billing party (NCCF)
    plus the company's challans, each at most Rs 99,997 with GST, worked out when printed."""

    __tablename__ = "challans"
    __table_args__ = (UniqueConstraint("number"), WS)
    number: Mapped[int]  # DC number, kept on every reprint
    date: Mapped[date]  # delivery date
    order_date: Mapped[date | None]
    order_no: Mapped[str | None] = mapped_column(String(50))
    project_id: Mapped[str] = mapped_column(String(36))
    category: Mapped[str] = mapped_column(String(10))  # its lines' type: dry, wet or mixed in Canteen; ration; vegetable
    company_id: Mapped[str] = mapped_column(String(36))  # Raghav or Rama
    billing_id: Mapped[str] = mapped_column(String(36))  # party on the full-value challan: NCCF
    delivery_to: Mapped[str | None] = mapped_column(String(200))  # where in the jail it went, printed on the challans
    remark: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)
    lines: Mapped[list["ChallanLine"]] = relationship(
        cascade="all, delete-orphan", order_by="ChallanLine.position"
    )


class ChallanLine(IdMixin, Base):
    __tablename__ = "challan_lines"
    __table_args__ = WS
    challan_id: Mapped[str] = mapped_column(ForeignKey("ws.challans.id", ondelete="CASCADE"))
    position: Mapped[int]
    item_id: Mapped[str] = mapped_column(String(36))
    # dry or wet: one Canteen DC can carry both (Dec 2026); set on every line, older ones from their DC
    category: Mapped[str | None] = mapped_column(String(10))
    delivered: Mapped[Decimal] = mapped_column(Money)
    accepted: Mapped[Decimal] = mapped_column(Money)
    final: Mapped[Decimal | None] = mapped_column(Money)  # None until the jail fixes it: accepted counts
    rate: Mapped[Decimal] = mapped_column(Money)  # sale rate, GST extra
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    purchase_rate: Mapped[Decimal | None] = mapped_column(Money)
    cc_qty: Mapped[Decimal | None] = mapped_column(Money)  # None: delivered - accepted; set to override
    supplier: Mapped[str | None] = mapped_column(String(150))
    supplier_invoice: Mapped[str | None] = mapped_column(String(50))
    demanded_item: Mapped[str | None] = mapped_column(String(200))  # Gat 2: what the jail asked for
    demanded_qty: Mapped[Decimal | None] = mapped_column(Money)
    adjusted: Mapped[Decimal | None] = mapped_column(Money)  # ADJ QTY on the Gat 1 / Gat 2 sheets
    remark: Mapped[str | None] = mapped_column(Text)


class CCSettlement(IdMixin, Base):
    """CC is settled by hand: each payment against the outstanding CC is one row."""

    __tablename__ = "cc_settlements"
    __table_args__ = WS
    date: Mapped[date]
    project_id: Mapped[str] = mapped_column(String(36))
    amount: Mapped[Decimal] = mapped_column(Money)
    remark: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)


# ---- Phase 3: money and purchases ----
# The payment sheets are per company across all workspaces, so funds and their entries are
# global; an entry may name the workspace it is for. Purchase bills are per workspace.

FUND_KINDS = ("bank", "cash")
ENTRY_KINDS = ("payment", "expense", "receipt", "transfer")
EXPENSE_TYPES = ("transport", "hamali", "porter", "diesel", "courier", "stationery", "petty", "other")
DELIVERY_TYPES = ("bus", "tempo", "parcel", "self")


class Fund(IdMixin, Base):
    """Where money is kept: Raghav's bank, Rama's bank, petty cash."""

    __tablename__ = "funds"
    name: Mapped[str] = mapped_column(String(100), unique=True)
    kind: Mapped[str] = mapped_column(String(10))  # one of FUND_KINDS
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"))
    opening_balance: Mapped[Decimal] = mapped_column(Money, default=0)
    opening_date: Mapped[date | None]  # the balance above is on the morning of this day
    active: Mapped[bool] = mapped_column(default=True)


class Entry(IdMixin, Base):
    """One movement of money: out of `fund_id` (payment, expense, transfer) or into it (receipt).
    A transfer also puts the amount into `to_fund_id`; it is not an expense."""

    __tablename__ = "fund_entries"
    date: Mapped[date]
    kind: Mapped[str] = mapped_column(String(10))  # one of ENTRY_KINDS
    fund_id: Mapped[str] = mapped_column(ForeignKey("funds.id"))
    to_fund_id: Mapped[str | None] = mapped_column(ForeignKey("funds.id"))
    amount: Mapped[Decimal] = mapped_column(Money)
    party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id", ondelete="SET NULL"))  # vendor paid
    name: Mapped[str | None] = mapped_column(String(150))  # paid to / received from, as written
    mode: Mapped[str | None] = mapped_column(String(20))  # NEFT, RTGS, UPI, IMPS, CASH, CHEQUE
    ref_no: Mapped[str | None] = mapped_column(String(60))  # UTR or cheque number
    against: Mapped[str | None] = mapped_column(String(200))  # what it is for: BANANA, PRINT
    bill_no: Mapped[str | None] = mapped_column(String(50))  # vendor's invoice no, as written
    bill_date: Mapped[date | None]
    workspace: Mapped[str | None] = mapped_column(String(10))
    bill_id: Mapped[str | None] = mapped_column(String(36))  # a purchase bill in `workspace`
    project_id: Mapped[str | None] = mapped_column(String(36))  # jail
    challan_no: Mapped[int | None]  # DC
    expense_type: Mapped[str | None] = mapped_column(String(20))  # one of EXPENSE_TYPES
    ordered_by: Mapped[str | None] = mapped_column(String(80))
    given_by: Mapped[str | None] = mapped_column(String(80))
    delivery_type: Mapped[str | None] = mapped_column(String(10))  # transport: one of DELIVERY_TYPES
    items: Mapped[str | None] = mapped_column(String(200))  # transport: what went
    qty: Mapped[str | None] = mapped_column(String(50))  # transport: "12 bags"
    time: Mapped[str | None] = mapped_column(String(10))  # transport: when it left
    remark: Mapped[str | None] = mapped_column(Text)
    attachment: Mapped[str | None] = mapped_column(String(100))  # an Attachment's name
    source: Mapped[str | None] = mapped_column(String(120))  # "Loaded from SEP-2026.xlsx"
    created_at: Mapped[datetime] = mapped_column(default=now)


class PurchaseBill(IdMixin, Base):
    __tablename__ = "purchase_bills"
    __table_args__ = (UniqueConstraint("party_id", "bill_no"), WS)
    party_id: Mapped[str] = mapped_column(String(36))  # vendor
    bill_no: Mapped[str] = mapped_column(String(50))
    date: Mapped[date]
    company_id: Mapped[str] = mapped_column(String(36))  # billed to Raghav or Rama
    project_id: Mapped[str | None] = mapped_column(String(36))  # purchased for: the jail
    round_off: Mapped[Decimal] = mapped_column(Money, default=0)
    remark: Mapped[str | None] = mapped_column(Text)
    attachment: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(default=now)
    lines: Mapped[list["PurchaseLine"]] = relationship(
        cascade="all, delete-orphan", order_by="PurchaseLine.position"
    )


class PurchaseLine(IdMixin, Base):
    __tablename__ = "purchase_lines"
    __table_args__ = WS
    bill_id: Mapped[str] = mapped_column(ForeignKey("ws.purchase_bills.id", ondelete="CASCADE"))
    position: Mapped[int]
    vendor_item: Mapped[str] = mapped_column(String(200))  # the name printed on the vendor's bill
    item_id: Mapped[str | None] = mapped_column(String(36))  # your item; None = not matched yet
    qty: Mapped[Decimal] = mapped_column(Money)
    rate: Mapped[Decimal] = mapped_column(Money)  # GST extra
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))


# ---- Phase 4: sales, payment-in, purchase orders and returns (all per workspace) ----

SALE_KINDS = ("invoice", "return")  # return = sale return / credit note
PURCHASE_DOC_KINDS = ("order", "return")  # return = purchase return / debit note


class SaleInvoice(IdMixin, Base):
    """An invoice to the billing party (NCCF, M.P. Bhutada), usually built from a month's DCs,
    or a sale return / credit note against one."""

    __tablename__ = "sale_invoices"
    __table_args__ = (UniqueConstraint("kind", "number"), WS)
    kind: Mapped[str] = mapped_column(String(10))  # one of SALE_KINDS
    number: Mapped[str] = mapped_column(String(50))  # Nccf/26-27/01305, PN/YCJ/00145
    date: Mapped[date]
    billing_id: Mapped[str] = mapped_column(String(36))  # NCCF or M.P. Bhutada
    company_id: Mapped[str] = mapped_column(String(36))  # Raghav or Rama
    project_id: Mapped[str | None] = mapped_column(String(36))  # jail
    against_id: Mapped[str | None] = mapped_column(String(36))  # a return: the invoice it reduces
    share_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=6)  # billing party's cut; Raghav gets the rest
    return_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=12)  # of the amount, to be returned
    round_off: Mapped[Decimal] = mapped_column(Money, default=0)
    remark: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)
    lines: Mapped[list["SaleLine"]] = relationship(cascade="all, delete-orphan", order_by="SaleLine.position")
    challans: Mapped[list["SaleChallan"]] = relationship(cascade="all, delete-orphan")


class SaleLine(IdMixin, Base):
    __tablename__ = "sale_lines"
    __table_args__ = WS
    invoice_id: Mapped[str] = mapped_column(ForeignKey("ws.sale_invoices.id", ondelete="CASCADE"))
    position: Mapped[int]
    item_id: Mapped[str] = mapped_column(String(36))
    qty: Mapped[Decimal] = mapped_column(Money)
    rate: Mapped[Decimal] = mapped_column(Money)  # GST extra
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))


class SaleChallan(IdMixin, Base):
    """A DC billed on an invoice; a DC goes on one invoice only."""

    __tablename__ = "sale_challans"
    __table_args__ = (UniqueConstraint("challan_id"), WS)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("ws.sale_invoices.id", ondelete="CASCADE"))
    challan_id: Mapped[str] = mapped_column(String(36))


class PaymentIn(IdMixin, Base):
    """A cheque from the billing party settling invoices, less TDS and GST deducted."""

    __tablename__ = "payments_in"
    __table_args__ = WS
    date: Mapped[date]
    billing_id: Mapped[str] = mapped_column(String(36))
    fund_id: Mapped[str | None] = mapped_column(String(36))  # None: already on the payment sheet
    entry_id: Mapped[str | None] = mapped_column(String(36))  # the receipt this made in the fund
    mode: Mapped[str | None] = mapped_column(String(20))
    ref_no: Mapped[str | None] = mapped_column(String(60))  # cheque or UTR number
    remark: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)
    lines: Mapped[list["PaymentInLine"]] = relationship(cascade="all, delete-orphan", order_by="PaymentInLine.position")


class PaymentInLine(IdMixin, Base):
    __tablename__ = "payment_in_lines"
    __table_args__ = WS
    payment_id: Mapped[str] = mapped_column(ForeignKey("ws.payments_in.id", ondelete="CASCADE"))
    position: Mapped[int]
    invoice_id: Mapped[str | None] = mapped_column(String(36))  # None: an invoice from before the app
    invoice_no: Mapped[str] = mapped_column(String(50))
    amount: Mapped[Decimal] = mapped_column(Money)  # invoice amount settled
    tds: Mapped[Decimal] = mapped_column(Money, default=0)
    gst: Mapped[Decimal] = mapped_column(Money, default=0)  # GST deducted


class PurchaseDoc(IdMixin, Base):
    """A purchase order to a vendor, or a purchase return / debit note against a bill."""

    __tablename__ = "purchase_docs"
    __table_args__ = (UniqueConstraint("kind", "number"), WS)
    kind: Mapped[str] = mapped_column(String(10))  # one of PURCHASE_DOC_KINDS
    number: Mapped[str] = mapped_column(String(50))
    date: Mapped[date]
    party_id: Mapped[str] = mapped_column(String(36))  # vendor
    company_id: Mapped[str] = mapped_column(String(36))
    bill_id: Mapped[str | None] = mapped_column(String(36))  # a return: the bill it is against
    supply_to: Mapped[str | None] = mapped_column(String(150))  # an order: where the vendor delivers
    remark: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)
    lines: Mapped[list["PurchaseDocLine"]] = relationship(
        cascade="all, delete-orphan", order_by="PurchaseDocLine.position"
    )


class PurchaseDocLine(IdMixin, Base):
    __tablename__ = "purchase_doc_lines"
    __table_args__ = WS
    doc_id: Mapped[str] = mapped_column(ForeignKey("ws.purchase_docs.id", ondelete="CASCADE"))
    position: Mapped[int]
    item_id: Mapped[str] = mapped_column(String(36))
    qty: Mapped[Decimal] = mapped_column(Money)
    rate: Mapped[Decimal] = mapped_column(Money)  # GST extra
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))


# ---- Phase 5: settings, demand orders and vendor emails ----

class Setting(IdMixin, Base):
    """One app setting (Gmail account, AI provider, model and key). A secret's value is never shown or logged."""

    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(50), unique=True)
    value: Mapped[str | None] = mapped_column(Text)
    secret: Mapped[bool] = mapped_column(default=False)


class OrderItemName(IdMixin, Base):
    """How the jail's orders write an item ("मारी- (सनफिस्ट)- ३७ ग्रॅम"), learnt from confirmed orders."""

    __tablename__ = "order_item_names"
    written: Mapped[str] = mapped_column(String(300), unique=True)  # lower-case, spaces squeezed
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))


ORDER_VIA = ("whatsapp", "email", "hand", "portal", "other")


class DemandOrder(IdMixin, Base):
    """A jail's demand order: what to supply, by when, and which vendor brings each item."""

    __tablename__ = "demand_orders"
    __table_args__ = (UniqueConstraint("project_id", "number"), WS)
    number: Mapped[str] = mapped_column(String(50))  # the jail's order / letter no; DCs carry it as order_no
    order_date: Mapped[date]
    due_date: Mapped[date | None]  # deliver by; blank: order date + 7 days
    received_date: Mapped[date | None]
    received_via: Mapped[str | None] = mapped_column(String(10))  # one of ORDER_VIA
    project_id: Mapped[str] = mapped_column(String(36))
    category: Mapped[str] = mapped_column(String(10))  # its lines' type: dry, wet or mixed in Canteen; ration; vegetable
    company_id: Mapped[str] = mapped_column(String(36))  # who orders from the vendors: Raghav or Rama
    delivery_place: Mapped[str | None] = mapped_column(String(200))  # gate or section
    remark: Mapped[str | None] = mapped_column(Text)
    attachment: Mapped[str | None] = mapped_column(String(100))  # the order as received
    created_at: Mapped[datetime] = mapped_column(default=now)
    lines: Mapped[list["DemandLine"]] = relationship(cascade="all, delete-orphan", order_by="DemandLine.position")
    emails: Mapped[list["OrderEmail"]] = relationship(cascade="all, delete-orphan", order_by="OrderEmail.sent_at")


class DemandLine(IdMixin, Base):
    __tablename__ = "demand_lines"
    __table_args__ = WS
    order_id: Mapped[str] = mapped_column(ForeignKey("ws.demand_orders.id", ondelete="CASCADE"))
    position: Mapped[int]
    written: Mapped[str | None] = mapped_column(String(300))  # as on the jail's order
    item_id: Mapped[str | None] = mapped_column(String(36))  # None: not matched yet
    # dry or wet: one Canteen order can carry both (Dec 2026); set on every line, older ones from their order
    category: Mapped[str | None] = mapped_column(String(10))
    qty: Mapped[Decimal] = mapped_column(Money)
    vendor_id: Mapped[str | None] = mapped_column(String(36))
    sure: Mapped[bool] = mapped_column(default=True)  # False: the AI was unsure; shown in orange
    remark: Mapped[str | None] = mapped_column(Text)


class OrderEmail(IdMixin, Base):
    """An order emailed to one vendor, with the lines as sent, so a later change shows as unsent."""

    __tablename__ = "order_emails"
    __table_args__ = WS
    order_id: Mapped[str] = mapped_column(ForeignKey("ws.demand_orders.id", ondelete="CASCADE"))
    vendor_id: Mapped[str] = mapped_column(String(36))
    to: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(10))  # order, correction or cancel
    lines: Mapped[str] = mapped_column(Text)  # JSON [[item name, qty, unit], ...] as sent
    sent_at: Mapped[datetime] = mapped_column(default=now)


# ---- Phase 6: the daily checklist ----

CHECKLIST = (  # the DAILY LOG CHECK sheet's 12 tasks, in its order
    "Schedule deliveries as per order / priority",
    "Submit & collect DCs as per delivery",
    "Check for courier & follow up",
    "Filing",
    "Photos of the inward register to check submitted invoices",
    "Check purchase bills of Rama & Raghav, file them",
    "Purchase bills entry in Vyapar for Rama & Raghav",
    "Raise sale bill in Vyapar with qty",
    "Bank formalities",
    "Payment sheet update as per account statement",
    "Ration @ ADGP sheet updated",
    "Check budget on the BEAMS portal",
)


class ChecklistTick(IdMixin, Base):
    """One task of the daily checklist done on one day (shared by the whole business)."""

    __tablename__ = "checklist_ticks"
    __table_args__ = (UniqueConstraint("day", "task"),)
    day: Mapped[date]
    task: Mapped[int]  # 1-12, the position in CHECKLIST
    user_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(default=now)


class Attachment(Base):
    """A bill's or an expense's photo or PDF. Phase 8: kept in the database, not in data/attachments,
    so it goes to Supabase and into backups with everything else."""

    __tablename__ = "attachments"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)  # 32 hex digits + extension
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(default=now)
