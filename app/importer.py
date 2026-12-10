"""Store a fetched playlist in SQLite. Re-importing the same playlist replaces its items, never duplicates.

Work matching here is deliberately simple: a recording with an ISRC we already know joins that work;
anything else gets a new work. Chunk 5 adds the artist + title + duration fallback and merging.
"""
import sqlite3
from dataclasses import dataclass

from app.tidal import Playlist, Track

SOURCE = "tidal"


@dataclass
class ImportReport:
    playlist_db_id: int
    title: str | None
    tracks: int
    with_isrc: int
    new_recordings: int
    new_works: int
    skipped_items: int
    reimport: bool


def _recording(conn: sqlite3.Connection, t: Track, counts: dict) -> tuple[int, int]:
    """Return (recording_id, work_id), creating either if needed."""
    row = conn.execute("SELECT id, work_id FROM recordings WHERE source=? AND source_track_id=?",
                       (SOURCE, t.source_track_id)).fetchone()
    if row:
        conn.execute("UPDATE recordings SET isrc=?, artist=?, title=?, album=?, duration_s=? WHERE id=?",
                     (t.isrc, t.artist, t.title, t.album, t.duration_s, row["id"]))
        return row["id"], row["work_id"]
    work_id = None
    if t.isrc:
        hit = conn.execute("SELECT work_id FROM recordings WHERE isrc=? LIMIT 1", (t.isrc,)).fetchone()
        work_id = hit["work_id"] if hit else None
    if work_id is None:
        work_id = conn.execute("INSERT INTO works DEFAULT VALUES").lastrowid
        counts["works"] += 1
    rid = conn.execute(
        "INSERT INTO recordings(work_id, isrc, artist, title, album, duration_s, source, source_track_id)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (work_id, t.isrc, t.artist, t.title, t.album, t.duration_s, SOURCE, t.source_track_id)).lastrowid
    counts["recordings"] += 1
    return rid, work_id


def store_playlist(conn: sqlite3.Connection, pl: Playlist) -> ImportReport:
    counts = {"works": 0, "recordings": 0}
    with conn:  # one transaction: a failed import leaves nothing half-written
        row = conn.execute("SELECT id FROM playlists WHERE source=? AND source_id=?",
                           (SOURCE, pl.source_id)).fetchone()
        if row:
            pid = row["id"]
            conn.execute("UPDATE playlists SET title=?, owner=?, size=?, imported_at=datetime('now') WHERE id=?",
                         (pl.title, pl.owner, len(pl.tracks), pid))
            conn.execute("DELETE FROM playlist_items WHERE playlist_id=?", (pid,))
        else:
            pid = conn.execute("INSERT INTO playlists(source, source_id, title, owner, size) VALUES (?,?,?,?,?)",
                               (SOURCE, pl.source_id, pl.title, pl.owner, len(pl.tracks))).lastrowid
        for pos, t in enumerate(pl.tracks):
            rid, wid = _recording(conn, t, counts)
            conn.execute("INSERT INTO playlist_items(playlist_id, position, work_id, recording_id) VALUES (?,?,?,?)",
                         (pid, pos, wid, rid))
    return ImportReport(pid, pl.title, len(pl.tracks), sum(1 for t in pl.tracks if t.isrc),
                        counts["recordings"], counts["works"], pl.skipped_items, bool(row))


def import_playlist(conn: sqlite3.Connection, link_or_id: str, client=None) -> ImportReport:
    from app.tidal import TidalClient
    client = client or TidalClient()
    return store_playlist(conn, client.playlist(link_or_id))
