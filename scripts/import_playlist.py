"""Import one or more Tidal playlists into the SQLite store.

Usage: python -m scripts.import_playlist LINK_OR_ID [LINK_OR_ID ...]
DB path comes from DB_PATH (default data/app.sqlite).
"""
import sys

from app import db
from app.importer import import_playlist

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    conn = db.connect()
    db.migrate(conn)
    for link in sys.argv[1:]:
        r = import_playlist(conn, link)
        print(f"{'re-imported' if r.reimport else 'imported'} {r.title!r}: {r.tracks} tracks, "
              f"{r.with_isrc} with ISRC, {r.new_recordings} new recordings, {r.new_works} new works, "
              f"{r.skipped_items} skipped items")
    print("totals:", {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                      for t in ("playlists", "playlist_items", "recordings", "works")})
