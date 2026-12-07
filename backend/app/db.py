"""Database setup.

Two kinds of database, same tables:
- On this laptop (the default): SQLite files in data/. global.db holds what all workspaces share
  (users, companies, items, parties, projects); canteen.db, gat1.db and gat2.db are attached to the
  same connection under their own names.
- Supabase (Postgres), when DATABASE_URL is set in backend/.env: global tables in the public schema,
  workspace tables in the schemas canteen, gat1 and gat2.
"""
import json
import os
import ssl
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import String, create_engine, event, insert, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.schema import CreateColumn

load_dotenv(Path(__file__).resolve().parents[1] / ".env")  # backend/.env, never shared: it holds the database password
# APP_DATA_DIR moves the database files, e.g. to a test folder or a server disk.
DATA_DIR = Path(os.environ.get("APP_DATA_DIR") or Path(__file__).resolve().parents[2] / "data")
DATABASE_URL = os.environ.get("DATABASE_URL")  # Supabase's "Session pooler" connection string; unset = SQLite in DATA_DIR
WORKSPACES = ("canteen", "gat1", "gat2")
COMPANIES = ("Raghav Enterprises", "Rama Enterprises")
BILLING_PARTIES = ("NCCF", "M.P. Bhutada")
PROJECTS = (
    {"name": "Yerwada Central Jail", "code": "YCJ", "workspaces": "canteen,gat1,gat2"},
    {"name": "Yerwada Open Jail", "code": "YOJ", "workspaces": "canteen,gat1"},
)


def now() -> datetime:
    # Naive UTC: SQLite stores no time zone, and Postgres `timestamp` will match later.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class IdMixin:
    # Text UUIDs, so a device can make the ID itself while offline (Phase 7).
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)


SessionLocal = sessionmaker(expire_on_commit=False)


def make_engine(data_dir: Path, url: str | None = None):
    if url:
        return _postgres(url)
    data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{data_dir / 'global.db'}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _attach_workspaces(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        for ws in WORKSPACES:
            cur.execute(f"ATTACH DATABASE ? AS {ws}", (str(data_dir / f"{ws}.db"),))
        for schema in ("main", *WORKSPACES):
            cur.execute(f"PRAGMA {schema}.journal_mode=WAL")  # lets 1-4 users read while one writes
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return engine


def _postgres(url: str):
    # pg8000 is pure Python: Windows Application Control on this laptop blocks compiled database drivers
    u = make_url(url).set(drivername="postgresql+pg8000")
    u = u.difference_update_query(["sslmode"])  # libpq's option; pg8000 takes an ssl_context instead
    args = {}
    if u.host not in ("localhost", "127.0.0.1"):
        # shortcut: encrypted but the server's certificate is not checked, like Supabase's own sslmode=require
        # strings; add Supabase's CA certificate here if the app ever runs on an untrusted network
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        args["ssl_context"] = ctx
    engine = create_engine(u, connect_args=args, pool_pre_ping=True)

    @event.listens_for(engine, "handle_error")
    def _constraint_errors(ctx):
        # pg8000 calls only a duplicate an IntegrityError; a row still in use (23503) and the other
        # constraint errors (class 23) become one too, as with SQLite, so "used elsewhere" still shows
        err = ctx.original_exception.args[0] if ctx.original_exception.args else None
        if isinstance(err, dict) and str(err.get("C", "")).startswith("23") \
                and not isinstance(ctx.sqlalchemy_exception, IntegrityError):
            return IntegrityError(ctx.statement, ctx.parameters, ctx.original_exception)

    return engine


def _ws_engine(engine, ws: str):
    return engine.execution_options(schema_translate_map={"ws": ws})


def workspace_session(ws: str) -> Session:
    """A session whose workspace tables are those of `ws`; global tables work as usual."""
    session = SessionLocal(bind=_ws_engine(SessionLocal.kw["bind"], ws))
    session.info["workspace"] = ws
    return session


def tables(kind: str):
    """'global' or 'ws' tables, parents before children."""
    from . import models  # noqa: F401  (registers the tables)

    return [t for t in Base.metadata.sorted_tables if (t.schema == "ws") == (kind == "ws")]


def create_tables(engine):
    """New tables, and new columns on tables that already hold data (Phase 8: no more wiping data/)."""
    if engine.dialect.name == "postgresql":
        with engine.begin() as c:
            for ws in WORKSPACES:
                c.execute(text(f"CREATE SCHEMA IF NOT EXISTS {ws}"))
    Base.metadata.create_all(engine, tables=tables("global"))
    with engine.begin() as c:
        _add_new_columns(c, tables("global"), None)
    from .models import Challan, ChallanLine, DemandLine, DemandOrder

    lines, dcs = ChallanLine.__table__, Challan.__table__
    dlines, orders = DemandLine.__table__, DemandOrder.__table__
    for ws in WORKSPACES:  # the same workspace tables in each workspace file / schema
        Base.metadata.create_all(_ws_engine(engine, ws), tables=tables("ws"))
        with _ws_engine(engine, ws).begin() as c:
            _add_new_columns(c, tables("ws"), ws)
            # DC lines got their own dry / wet in Dec 2026: lines saved before that take their DC's
            c.execute(lines.update().where(lines.c.category.is_(None)).values(
                category=select(dcs.c.category).where(dcs.c.id == lines.c.challan_id).scalar_subquery()))
            # demand order lines likewise, from their order
            c.execute(dlines.update().where(dlines.c.category.is_(None)).values(
                category=select(orders.c.category).where(orders.c.id == dlines.c.order_id).scalar_subquery()))


def _add_new_columns(conn, tables, schema):
    """create_all leaves existing tables alone: add the columns a newer version of the app brought.
    shortcut: only adds columns (no renames, type changes or foreign keys); bring in Alembic when one is needed."""
    insp = inspect(conn)
    for t in tables:
        have = {c["name"] for c in insp.get_columns(t.name, schema=schema)}
        for col in t.columns:
            if col.name in have:
                continue
            if not col.nullable and col.server_default is None:
                raise RuntimeError(f"New column {t.name}.{col.name} needs nullable=True or a server_default")
            where = f"{schema}.{t.name}" if schema else t.name
            conn.execute(text(f"ALTER TABLE {where} ADD COLUMN {CreateColumn(col).compile(dialect=conn.dialect)}"))


def init_db(data_dir: Path = DATA_DIR, url: str | None = None):
    from . import models

    engine = make_engine(data_dir, url)
    SessionLocal.configure(bind=engine)
    create_tables(engine)
    with SessionLocal() as s:
        # Known masters, added once on a fresh database; all editable afterwards.
        if s.scalar(select(models.Company.id).limit(1)) is None:
            s.add_all(models.Company(name=n) for n in COMPANIES)
        if s.scalar(select(models.Project.id).limit(1)) is None:
            s.add_all(models.Project(**p) for p in PROJECTS)
        if s.scalar(select(models.Party.id).limit(1)) is None:
            s.add_all(models.Party(name=n, type="billing") for n in BILLING_PARTIES)
        if s.scalar(select(models.Fund.id).limit(1)) is None:
            companies = dict(s.execute(select(models.Company.name, models.Company.id)).all())
            s.add_all(models.Fund(name=f"{n} bank", kind="bank", company_id=companies.get(n)) for n in COMPANIES)
            s.add(models.Fund(name="Petty cash", kind="cash"))
        s.commit()
    return engine


# ---- Audit trail: every insert, update and delete through the ORM is logged. ----

AUDIT_SKIP = {"audit_log", "auth_sessions", "attachments"}  # attachments: the file itself, not worth a copy
REDACT = {"password_hash"}


def _values(obj, side: str | None = None) -> dict:
    """All column values, or with side='old'/'new' only the columns that changed."""
    state = inspect(obj)
    out = {}
    for attr in state.mapper.column_attrs:
        key = attr.key
        if side:
            hist = state.attrs[key].history
            vals = hist.deleted if side == "old" else hist.added
            if not vals:
                continue
            val = vals[0]
        else:
            val = getattr(obj, key)
        secret = key == "value" and getattr(obj, "secret", False)  # a setting holding a key or password
        out[key] = "***" if key in REDACT or secret else val
    return out


def _dump(d: dict) -> str | None:
    return json.dumps(d, default=str) if d else None


@event.listens_for(Session, "after_flush")
def _write_audit(session: Session, _ctx):
    from .models import AuditLog

    rows = []
    changes = (("create", session.new), ("update", session.dirty), ("delete", session.deleted))
    for action, objs in changes:
        for obj in objs:
            if obj.__table__.name in AUDIT_SKIP:
                continue
            if action == "update":
                old, new = _values(obj, "old"), _values(obj, "new")
                if not new:
                    continue
            elif action == "create":
                old, new = {}, _values(obj)
            else:
                old, new = _values(obj), {}
            rows.append(
                {
                    "at": now(),
                    "user_id": session.info.get("user_id"),
                    "workspace": session.info.get("workspace"),
                    "table_name": obj.__table__.name,
                    "record_id": str(getattr(obj, "id", "")),
                    "action": action,
                    "old": _dump(old),
                    "new": _dump(new),
                }
            )
    if rows:
        # Core insert: adding ORM objects inside after_flush is not allowed.
        session.connection().execute(insert(AuditLog.__table__), rows)
