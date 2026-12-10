import pytest

from app import db
from app.importer import store_playlist
from app.tidal import Playlist, Track
from app.works import collapse_all, match_key, normalise_artist, normalise_title


@pytest.mark.parametrize("raw,expected", [
    ("Wish You Were Here (Remastered 2011)", "wish you were here"),
    ("Wish You Were Here - 2011 Remaster", "wish you were here"),
    ("Paint It, Black (Mono Version)", "paint it black"),
    ("Hey Ya! [Single Version]", "hey ya"),
    ("Señorita (feat. Someone)", "senorita"),
    ("Stuck With You", "stuck with you"),
    ("Patience (Live)", "patience live"),
    ("Smells Like Teen Spirit - Butch Vig Mix", "smells like teen spirit butch vig mix"),  # named mix kept
])
def test_normalise_title(raw, expected):
    assert normalise_title(raw) == expected


def test_normalise_artist():
    assert normalise_artist("Guns N' Roses") == normalise_artist("Guns N Roses") == "guns n roses"
    assert normalise_artist("The Beatles") == normalise_artist("Beatles") == "beatles"
    assert normalise_artist("Simon & Garfunkel, Someone") == "simon and garfunkel"
    assert normalise_artist("Beyoncé feat. Jay-Z") == "beyonce"


def tr(tid, title, isrc=None, artist="Pink Floyd", dur=334):
    return Track(str(tid), isrc, title, artist, "Album", dur)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "w.sqlite"))
    db.migrate(c)
    return c


def works_of(conn):
    return {r["source_track_id"]: r["work_id"] for r in conn.execute("SELECT source_track_id, work_id FROM recordings")}


def test_remaster_and_duplicates_collapse_distinct_stay_apart(conn):
    store_playlist(conn, Playlist("p1", "one", None, [
        tr(1, "Wish You Were Here", "GBN9Y1100001", dur=334),
        tr(2, "Wish You Were Here (Remastered 2011)", "GBN9Y1100099", dur=335),  # other ISRC, 1 s longer
        tr(3, "Wish You Were Here", "GBN9Y1100001", dur=334),                    # duplicate: same ISRC
        tr(4, "Wish You Were Here (Live)", None, dur=520),                       # live: different song entry
        tr(5, "Wish You Were Here", None, artist="Sparklehorse", dur=226),       # same title, other artist
        tr(6, "Shine On You Crazy Diamond", None, dur=334),                      # same artist+length, other title
        tr(7, "Wish You Were Here (Radio Edit)", None, dur=290),                 # edit, much shorter
        tr(8, "Wish You Were Here", None, dur=345),                              # same name, 11 s off
    ]))
    w = works_of(conn)
    assert w["1"] == w["2"] == w["3"]
    others = [w[k] for k in "45678"]
    assert len(set(others) | {w["1"]}) == 6
    assert conn.execute("SELECT count(*) FROM works").fetchone()[0] == 6


def test_single_vs_album_across_playlists(conn):
    store_playlist(conn, Playlist("p1", "a", None, [tr(1, "Hey Ya!", "US1", "OutKast", 235)]))
    store_playlist(conn, Playlist("p2", "b", None, [tr(2, "Hey Ya! - Single Version", "US2", "Outkast", 233)]))
    w = works_of(conn)
    assert w["1"] == w["2"]
    items = conn.execute("SELECT DISTINCT work_id FROM playlist_items").fetchall()
    assert len(items) == 1  # both playlists now point at one work: the intersection step will see it


def test_missing_duration_never_fuzzy_matches(conn):
    store_playlist(conn, Playlist("p1", "a", None, [tr(1, "Song", None, dur=200), tr(2, "Song", None, dur=None)]))
    w = works_of(conn)
    assert w["1"] != w["2"]


def test_collapse_all_merges_old_rows_and_is_idempotent(conn):
    # simulate rows stored by the Chunk 4 importer: no match_key, separate works
    for i, (title, isrc, dur) in enumerate([("Time", "A", 413), ("Time (2011 Remaster)", "B", 412), ("Money", "C", 382)], 1):
        wid = conn.execute("INSERT INTO works DEFAULT VALUES").lastrowid
        conn.execute("INSERT INTO recordings(work_id, isrc, artist, title, duration_s, source, source_track_id)"
                     " VALUES (?,?,?,?,?,?,?)", (wid, isrc, "Pink Floyd", title, dur, "tidal", str(i)))
    pid = conn.execute("INSERT INTO playlists(source, source_id) VALUES ('tidal','p')").lastrowid
    for pos in range(3):
        conn.execute("INSERT INTO playlist_items(playlist_id, position, work_id) VALUES (?,?,?)", (pid, pos, pos + 1))
    conn.commit()
    assert collapse_all(conn) == {"keys_filled": 3, "merged_works": 1}
    w = works_of(conn)
    assert w["1"] == w["2"] != w["3"]
    assert [r[0] for r in conn.execute("SELECT work_id FROM playlist_items ORDER BY position")] == [1, 1, 3]
    assert conn.execute("SELECT count(*) FROM works").fetchone()[0] == 2
    assert collapse_all(conn) == {"keys_filled": 0, "merged_works": 0}


def test_match_key_shape():
    assert match_key("The Beatles", "Let It Be - Remastered 2009") == "beatles|let it be"
