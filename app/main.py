"""Two song radio web server (skeleton)."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from app import db


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db.connect()
    db.migrate(conn)
    conn.close()
    yield


app = FastAPI(title="Two song radio", lifespan=lifespan)


@app.get("/health")
def health():
    conn = db.connect()
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        works = conn.execute("SELECT count(*) FROM works").fetchone()[0]
        playlists = conn.execute("SELECT count(*) FROM playlists").fetchone()[0]
    finally:
        conn.close()
    return {"status": "ok", "tables": tables, "works": works, "playlists": playlists}


@app.get("/", response_class=HTMLResponse)
def index():
    return "<!doctype html><title>Two song radio</title><h1>Two song radio</h1><p>Coming soon.</p>"
