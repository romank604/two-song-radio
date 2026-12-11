import pytest
from fastapi.testclient import TestClient

from app import db, songs
from app.importer import store_playlist
from app.tidal import Playlist, TidalClient, Track

KARMA = Track("58990516", "GBAYE9701368", "Karma Police", "Radiohead", "OK Computer", 264)
KARMA_LIVE = Track("35087858", "USSE91334914", "Karma Police (Live)", "Radiohead", "Released!", 249)
FG1 = Track("108022691", "USPR36500094", "Feeling Good", "NINA SIMONE", "I Put A Spell On You", 178)
FG2 = Track("223887092", "USUM72205529", "Feeling Good", "NINA SIMONE", "I Put A Spell On You", 178)
FG_REMIX = Track("21023098", "USUM71307274", "Feeling Good (Bassnectar Remix)", "NINA SIMONE", "Verve", 226)


def raw(t: Track, aid="a1", alid="al1"):
    return {"id": t.source_track_id, "type": "tracks",
            "attributes": {"title": t.title, "isrc": t.isrc, "duration": f"PT{t.duration_s}S"},
            "relationships": {"artists": {"data": [{"id": aid, "type": "artists"}]},
                              "albums": {"data": [{"id": alid, "type": "albums"}]}}}


class FakeFetch:
    """Answers the new search form and single-track fetch like Tidal does."""

    def __call__(self, url, headers, data):
        if "oauth2/token" in url:
            return {"access_token": "tok", "expires_in": 14400}
        if "/searchResults?" in url:
            assert "filter%5Bquery%5D=radiohead+karma" in url
            refs = [{"id": t.source_track_id, "type": "tracks"} for t in (KARMA, KARMA_LIVE)]
            return {"data": [{"id": "x", "type": "searchResults", "relationships": {"tracks": {"data": refs}}}],
                    "included": [raw(KARMA), raw(KARMA_LIVE),
                                 {"id": "a1", "type": "artists", "attributes": {"name": "Radiohead"}},
                                 {"id": "al1", "type": "albums", "attributes": {"title": "OK Computer"}}]}
        if "/tracks/58990516?" in url:
            return {"data": raw(KARMA), "included": [
                {"id": "a1", "type": "artists", "attributes": {"name": "Radiohead"}},
                {"id": "al1", "type": "albums", "attributes": {"title": "OK Computer"}}]}
        raise AssertionError(url)


@pytest.fixture
def tidal():
    return TidalClient("id", "secret", fetch=FakeFetch(), min_interval_s=0)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "s.sqlite"))
    db.migrate(c)
    return c


def test_search_uses_filter_query_and_keeps_order(tidal):
    got = tidal.search_tracks("radiohead karma police")
    assert [t.title for t in got] == ["Karma Police", "Karma Police (Live)"]
    assert got[0].artist == "Radiohead" and got[0].isrc == "GBAYE9701368"


def test_empty_query_makes_no_call(tidal):
    assert tidal.search_tracks("  ") == []


def test_dedupe_merges_reissues_keeps_remix():
    assert songs.dedupe([FG1, FG2, FG_REMIX]) == [FG1, FG_REMIX]
    assert songs.dedupe([KARMA, KARMA_LIVE]) == [KARMA, KARMA_LIVE]


def test_resolve_joins_existing_work(conn, tidal):
    # The same song was already imported from a playlist under another Tidal ID with the same ISRC.
    other = Track("999", KARMA.isrc, "Karma Police", "Radiohead", "Compilation", 264)
    store_playlist(conn, Playlist("p1", "x", None, [other]))
    existing = conn.execute("SELECT work_id FROM recordings WHERE source_track_id='999'").fetchone()[0]
    r = songs.resolve(conn, tidal, "58990516")
    assert r["work_id"] == existing
    assert songs.resolve(conn, tidal, "58990516")["recording_id"] == r["recording_id"]  # no duplicate


def test_resolve_new_song_creates_work(conn, tidal):
    r = songs.resolve(conn, tidal, "58990516")
    assert conn.execute("SELECT count(*) FROM works").fetchone()[0] == 1
    assert r["title"] == "Karma Police"


@pytest.fixture
def web(tmp_path, monkeypatch, tidal):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "w.sqlite"))
    from app.main import app, get_tidal
    app.dependency_overrides[get_tidal] = lambda: tidal
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_api_flow(web):
    assert web.get("/api/search?q=ra").json() == {"results": []}  # too short, no Tidal call
    res = web.get("/api/search?q=radiohead karma police").json()["results"]
    assert res[0]["source_track_id"] == "58990516"
    w = web.post("/api/resolve", json={"track_id": "58990516"}).json()
    assert w["work_id"] >= 1
    page = web.get(f"/pair?a={w['work_id']}&b={w['work_id']}").text
    assert "Radiohead - Karma Police" in page


def test_resolve_rejects_non_numeric_id(web):
    assert web.post("/api/resolve", json={"track_id": "../playlists/x"}).status_code == 400


def test_pair_unknown_work_404(web):
    assert web.get("/pair?a=1&b=2").status_code == 404


def test_index_has_two_inputs(web):
    page = web.get("/").text
    assert 'id="qa"' in page and 'id="qb"' in page


def test_calls_are_spaced_out(monkeypatch):
    import app.tidal as tm
    clock = {"t": 100.0}
    sleeps = []
    monkeypatch.setattr(tm.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(tm.time, "sleep", lambda s: (sleeps.append(s), clock.__setitem__("t", clock["t"] + s)))
    c = TidalClient("id", "secret", fetch=FakeFetch(), min_interval_s=1.5)
    c.track("58990516")  # token call + track call
    c.track("58990516")
    assert len(sleeps) == 2 and all(abs(s - 1.5) < 1e-9 for s in sleeps)


def test_search_cache_avoids_repeat_calls(tidal):
    songs._CACHE.clear()
    calls = []
    real = tidal.search_tracks
    tidal.search_tracks = lambda q, limit=20: (calls.append(q), real(q, limit))[1]
    songs.search(tidal, "radiohead karma police")
    songs.search(tidal, "  Radiohead  KARMA police ")
    assert len(calls) == 1
