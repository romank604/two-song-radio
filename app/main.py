"""Two song radio web server."""
import html
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app import db, songs

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db.connect()
    db.migrate(conn)
    conn.close()
    yield


app = FastAPI(title="Two song radio", lifespan=lifespan)
_tidal = None


def get_tidal():
    """One shared client so the app-only token (valid 4 hours) is reused. Tests override this."""
    global _tidal
    if _tidal is None:
        from app.tidal import TidalClient
        _tidal = TidalClient()
    return _tidal


def get_conn():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


@app.get("/health")
def health(conn=Depends(get_conn)):
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    works = conn.execute("SELECT count(*) FROM works").fetchone()[0]
    playlists = conn.execute("SELECT count(*) FROM playlists").fetchone()[0]
    return {"status": "ok", "tables": tables, "works": works, "playlists": playlists}


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC / "index.html").read_text()


@app.get("/api/search")
def api_search(q: str = Query("", max_length=200), tidal=Depends(get_tidal)):
    if len(q.strip()) < 2:
        return {"results": []}
    try:
        return {"results": songs.search(tidal, q)}
    except RuntimeError as e:
        raise HTTPException(502, f"Tidal search failed: {e}")


class Pick(BaseModel):
    track_id: str


@app.post("/api/resolve")
def api_resolve(pick: Pick, conn=Depends(get_conn), tidal=Depends(get_tidal)):
    if not re.fullmatch(r"\d{1,15}", pick.track_id):
        raise HTTPException(400, "track_id must be a Tidal track number")
    try:
        return songs.resolve(conn, tidal, pick.track_id)
    except RuntimeError as e:
        raise HTTPException(502, f"Tidal track fetch failed: {e}")


@app.get("/pair", response_class=HTMLResponse)
def pair(a: int, b: int, conn=Depends(get_conn)):
    """Placeholder result page until Chunks 8-11 (find, group, offer) exist."""
    def label(work_id: int) -> str:
        r = conn.execute("SELECT artist, title FROM recordings WHERE work_id=? ORDER BY id LIMIT 1",
                         (work_id,)).fetchone()
        if not r:
            raise HTTPException(404, f"unknown song {work_id}")
        return html.escape(f"{r['artist']} - {r['title']}")
    return (f"<!doctype html><meta charset=utf-8><title>Two song radio</title>"
            f"<h1>Two song radio</h1><p>Song A: {label(a)} (work {a})<br>Song B: {label(b)} (work {b})</p>"
            f"<p>Finding playlists with both songs comes next (Chunk 8).</p><p><a href='/'>Back</a></p>")
