"""Re-check all stored recordings and merge works that are the same song (see app/works.py).

Usage: python -m scripts.collapse_works   (DB path from DB_PATH, default data/app.sqlite)
"""
from app import db
from app.works import collapse_all

if __name__ == "__main__":
    conn = db.connect()
    db.migrate(conn)
    print(collapse_all(conn))
    print("works:", conn.execute("SELECT count(*) FROM works").fetchone()[0],
          "recordings:", conn.execute("SELECT count(*) FROM recordings").fetchone()[0])
