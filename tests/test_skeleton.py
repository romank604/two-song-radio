import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import db

EXPECTED = {"works", "recordings", "playlists", "playlist_items", "events", "schema_migrations"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.sqlite"))
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_migrate_creates_tables_and_is_idempotent(tmp_path):
    conn = db.connect(str(tmp_path / "m.sqlite"))
    assert db.migrate(conn) == ["001_initial.sql", "002_match_key.sql"]
    assert db.migrate(conn) == []
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert EXPECTED <= names


def test_foreign_keys_enforced(tmp_path):
    conn = db.connect(str(tmp_path / "f.sqlite"))
    db.migrate(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO recordings(work_id, artist, title, source, source_track_id) VALUES (999, 'a', 't', 'tidal', '1')")


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert EXPECTED <= set(body["tables"])
    assert body["works"] == 0


def test_index(client):
    assert "Two song radio" in client.get("/").text
