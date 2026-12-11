import pytest

from app import db
from app.importer import import_playlist
from app.tidal import TidalClient, parse_duration, parse_playlist_id

PID = "f5c681a5-3a29-420b-9108-dd497550242b"
PID2 = "00000000-0000-4000-8000-000000000002"


def track(tid, title, isrc, artist_id="a1", album_id="al1", dur="PT3M42S"):
    return {"id": tid, "type": "tracks",
            "attributes": {"title": title, "isrc": isrc, "duration": dur},
            "relationships": {"artists": {"data": [{"id": artist_id, "type": "artists"}]},
                              "albums": {"data": [{"id": album_id, "type": "albums"}]}}}


ARTIST = {"id": "a1", "type": "artists", "attributes": {"name": "Guns N' Roses"}}
ALBUM = {"id": "al1", "type": "albums", "attributes": {"title": "Appetite"}}


class FakeTidal:
    """Serves a 2-page playlist (with one video) and a second playlist sharing an ISRC."""

    def __init__(self):
        self.calls = []

    def __call__(self, url, headers, data):
        self.calls.append(url)
        if "oauth2/token" in url:
            return {"access_token": "tok", "expires_in": 14400}
        assert headers["Authorization"] == "Bearer tok"
        if f"/playlists/{PID}/relationships/items" in url:
            if "cursor" not in url:
                return {"data": [{"id": "1", "type": "tracks"}, {"id": "v9", "type": "videos"},
                                 {"id": "2", "type": "tracks"}],
                        "included": [track("1", "Welcome", "USGF18714801"), track("2", "Patience", "USGF18800001"),
                                     ARTIST, ALBUM],
                        "links": {"next": f"/playlists/{PID}/relationships/items?include=items&page%5Bcursor%5D=abc"}}
            return {"data": [{"id": "3", "type": "tracks"}],
                    "included": [track("3", "Estranged", None, dur="PT9M24S"), ARTIST, ALBUM], "links": {}}
        if f"/playlists/{PID2}/relationships/items" in url:
            # track 99 is a different Tidal ID (e.g. a compilation) with Patience's ISRC
            return {"data": [{"id": "99", "type": "tracks"}],
                    "included": [track("99", "Patience", "USGF18800001"), ARTIST, ALBUM], "links": {}}
        if f"/playlists/{PID}" in url:
            return {"data": {"id": PID, "attributes": {"name": "GnR Vncvr concert"}}, "included": []}
        if f"/playlists/{PID2}" in url:
            return {"data": {"id": PID2, "attributes": {"name": "Other"}}, "included": []}
        raise AssertionError(url)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "i.sqlite"))
    db.migrate(c)
    return c


@pytest.fixture
def client():
    return TidalClient("id", "secret", fetch=FakeTidal(), min_interval_s=0)


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_parse_playlist_id():
    for link in (f"https://tidal.com/playlist/{PID}", f"https://listen.tidal.com/playlist/{PID}?play=true",
                 f"https://tidal.com/browse/playlist/{PID.upper()}", PID):
        assert parse_playlist_id(link) == PID
    with pytest.raises(ValueError):
        parse_playlist_id("https://tidal.com/album/12345")


def test_parse_duration():
    assert parse_duration("PT5M1S") == 301
    assert parse_duration("PT1H2M3S") == 3723
    assert parse_duration("PT45S") == 45
    assert parse_duration(None) is None


def test_import_follows_paging_and_skips_videos(conn, client):
    r = import_playlist(conn, f"https://tidal.com/playlist/{PID}", client)
    assert (r.tracks, r.with_isrc, r.skipped_items, r.reimport) == (3, 2, 1, False)
    rows = conn.execute("SELECT r.title, r.artist, r.album, r.duration_s FROM playlist_items i"
                        " JOIN recordings r ON r.id = i.recording_id ORDER BY i.position").fetchall()
    assert [tuple(x) for x in rows] == [("Welcome", "Guns N' Roses", "Appetite", 222),
                                        ("Patience", "Guns N' Roses", "Appetite", 222),
                                        ("Estranged", "Guns N' Roses", "Appetite", 564)]
    assert conn.execute("SELECT title, size FROM playlists").fetchone()[:] == ("GnR Vncvr concert", 3)


def test_reimport_does_not_duplicate(conn, client):
    import_playlist(conn, PID, client)
    before = {t: count(conn, t) for t in ("playlists", "playlist_items", "recordings", "works")}
    r = import_playlist(conn, PID, client)
    assert r.reimport and r.new_recordings == 0 and r.new_works == 0
    assert {t: count(conn, t) for t in before} == before == {
        "playlists": 1, "playlist_items": 3, "recordings": 3, "works": 3}


def test_same_isrc_other_tidal_id_joins_existing_work(conn, client):
    import_playlist(conn, PID, client)
    r = import_playlist(conn, PID2, client)
    assert r.new_recordings == 1 and r.new_works == 0
    works = conn.execute("SELECT DISTINCT work_id FROM recordings WHERE isrc='USGF18800001'").fetchall()
    assert len(works) == 1


def test_token_is_reused(conn):
    fake = FakeTidal()
    c = TidalClient("id", "secret", fetch=fake, min_interval_s=0)
    import_playlist(conn, PID, c)
    assert sum("oauth2/token" in u for u in fake.calls) == 1
