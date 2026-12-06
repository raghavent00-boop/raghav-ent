"""Backups, and moving the data between databases (Phase 8).

One copy serves three uses:
- Utilities -> Backup: every table copied into fresh SQLite files, zipped, downloaded.
- Moving the laptop's data to Supabase (DATABASE_URL in backend/.env), from the backend folder:
      .venv\\Scripts\\python -m app.backup ..\\data supabase
- Restoring a backup: unzip it into a folder, then
      .venv\\Scripts\\python -m app.backup <that folder> supabase     (or an empty folder instead of supabase)
- Only the item list and its dated prices (HSN, GST, units kept; default vendors left blank), add "items":
      .venv\\Scripts\\python -m app.backup ..\\data supabase items
The tables copied into must be empty.
"""
import io
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, insert, select, text

from .auth import owner_only
from .db import DATABASE_URL, WORKSPACES, SessionLocal, create_tables, make_engine, tables
from .models import User

router = APIRouter(prefix="/api")
BATCH = 500
ITEMS = ("items", "item_rates")


def copy_all(src, dst, only: tuple[str, ...] = ()) -> dict[str, int]:
    """Every row of every table (or of the `only` tables) from engine `src` into engine `dst`, which must hold
    none of those rows yet."""
    create_tables(src)  # an older backup or data folder gets this version's tables first, as the app does at start
    create_tables(dst)
    counts = {}
    with src.connect() as s, dst.begin() as d:
        if src.dialect.name == "postgresql":
            s.execution_options(isolation_level="REPEATABLE READ")  # all tables as they were at one moment
        for schema, kind in [(None, "global"), *((ws, "ws") for ws in WORKSPACES)]:
            opts = {"schema_translate_map": {"ws": schema}} if schema else {}
            for t in tables(kind):
                if only and t.name not in only:
                    continue
                where = f"{schema}.{t.name}" if schema else t.name
                if d.execute(select(func.count()).select_from(t), execution_options=opts).scalar():
                    raise ValueError(f"{where} already has data: copy only into an empty database")
                counts[where] = 0
                for rows in s.execute(select(t), execution_options=opts).mappings().partitions(BATCH):
                    rows = [dict(r) for r in rows]
                    if only and t.name == "items":  # the vendors stay behind
                        rows = [{**r, "default_vendor_id": None} for r in rows]
                    d.execute(insert(t), rows, execution_options=opts)
                    counts[where] += len(rows)
        if dst.dialect.name == "postgresql" and not only:  # audit_log ids came along: move its counter past them
            d.execute(text("SELECT setval(pg_get_serial_sequence('audit_log', 'id'), COALESCE(MAX(id), 0) + 1, false)"
                           " FROM audit_log"))
    return counts


@router.get("/backup")
def download_backup(_: User = Depends(owner_only)):
    """The whole business (all workspaces, money, users, attachments) as one zip of SQLite files."""
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        dst = make_engine(Path(tmp))
        try:
            copy_all(SessionLocal.kw["bind"], dst)
        finally:
            dst.dispose()  # closes the files, so they can be zipped and the folder removed
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name in ("global", *WORKSPACES):
                z.write(Path(tmp) / f"{name}.db", f"{name}.db")
    name = f"Backup {datetime.now():%Y-%m-%d %H%M}.zip"
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def engine_for(where: str, source: bool):
    """'supabase' = DATABASE_URL from backend/.env; a postgresql:// address; else a folder of .db files."""
    if where == "supabase":
        if not DATABASE_URL:
            sys.exit("Put DATABASE_URL in backend/.env first")
        return make_engine(None, DATABASE_URL)
    if where.startswith("postgresql"):
        return make_engine(None, where)
    if source and not (Path(where) / "global.db").exists():
        sys.exit(f"No global.db in {where}")
    return make_engine(Path(where))


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or sys.argv[3:] not in ([], ["items"]):
        sys.exit(__doc__)
    try:
        counts = copy_all(engine_for(sys.argv[1], True), engine_for(sys.argv[2], False), ITEMS if sys.argv[3:] else ())
    except ValueError as e:
        sys.exit(str(e))
    for where, n in counts.items():
        if n:
            print(f"{n:7}  {where}")
    print(f"Copied {sum(counts.values())} rows.")
