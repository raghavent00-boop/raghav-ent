from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from . import ai, auth, backup, challans, history, masters, money, orders, purchases, reports, sales
from .db import DATA_DIR, DATABASE_URL, init_db

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"  # `npm run build` puts the website here


def create_app(data_dir: Path = DATA_DIR, dist: Path = DIST, url: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        engine = init_db(data_dir, url)
        yield
        engine.dispose()

    app = FastAPI(title="Jail Supply App", lifespan=lifespan)
    app.include_router(auth.router)
    app.include_router(masters.router)
    app.include_router(challans.router)
    app.include_router(history.router)
    app.include_router(purchases.router)
    app.include_router(money.router)
    app.include_router(sales.router)
    app.include_router(orders.router)
    app.include_router(ai.router)
    app.include_router(reports.router)
    app.include_router(backup.router)

    if (dist / "index.html").exists():  # Phase 7: one server for the website and its data, so it can be installed
        @app.get("/{path:path}", include_in_schema=False)
        def website(path: str):
            if path.startswith("api/"):
                raise HTTPException(404, "Not Found")
            f = (dist / path).resolve()
            # any other address is a page of the app: index.html, and the app's router shows the page
            ok = path and f.is_file() and f.is_relative_to(dist.resolve())
            return FileResponse(f if ok else dist / "index.html", headers={"Cache-Control": "no-cache"})
    return app


app = create_app(url=DATABASE_URL)  # Supabase when backend/.env sets it, else the files in data/
