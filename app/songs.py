"""Song input resolution (Chunk 7): text -> Tidal search results -> the user picks one -> a work ID.

search() de-duplicates results that are the same song by our own rule (app.works), so the
dropdown shows "Feeling Good" once instead of three identical reissues. Live versions and remixes
stay separate, because they are separate works.
resolve() fetches the picked track again by ID (never trusts what the browser sends back) and
stores it as a recording, joining an existing work or creating a new one.
"""
import sqlite3
from dataclasses import asdict

from app.importer import upsert_recording
from app.tidal import Track
from app.works import DURATION_TOLERANCE_S, match_key


def _same_song(a: Track, b: Track) -> bool:
    if a.isrc and a.isrc == b.isrc:
        return True
    if match_key(a.artist, a.title) != match_key(b.artist, b.title):
        return False
    if a.duration_s is None or b.duration_s is None:
        return False
    return abs(a.duration_s - b.duration_s) <= DURATION_TOLERANCE_S


def dedupe(tracks: list[Track]) -> list[Track]:
    out: list[Track] = []
    for t in tracks:
        if not any(_same_song(t, k) for k in out):
            out.append(t)
    return out


_CACHE: dict[str, list[dict]] = {}  # query -> results; saves Tidal calls on repeats (kept small)
_CACHE_MAX = 500


def search(client, query: str, limit: int = 8) -> list[dict]:
    key = " ".join(query.lower().split())
    if key not in _CACHE:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))  # drop the oldest
        _CACHE[key] = [asdict(t) for t in dedupe(client.search_tracks(query, limit=20))]
    return _CACHE[key][:limit]


def resolve(conn: sqlite3.Connection, client, track_id: str) -> dict:
    t = client.track(track_id)
    with conn:
        rid, wid = upsert_recording(conn, t)
    return {"work_id": wid, "recording_id": rid, **asdict(t)}
