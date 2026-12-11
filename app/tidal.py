"""Minimal Tidal API client (app-only token, client credentials).

Read a public playlist with its tracks, artists and albums; text-search tracks; fetch one track.
Reads TIDAL_CLIENT_ID and TIDAL_CLIENT_SECRET from the environment (never logs them).
The HTTP call is injectable (`fetch`) so tests run without network.
"""
import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

AUTH_URL = "https://auth.tidal.com/v1/oauth2/token"
API_BASE = "https://openapi.tidal.com/v2"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
DURATION_RE = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$")


def parse_playlist_id(link_or_id: str) -> str:
    """Accept a share link (tidal.com/playlist/..., listen.tidal.com/..., /browse/playlist/...) or a bare UUID."""
    m = UUID_RE.search(link_or_id or "")
    if not m:
        raise ValueError(f"no Tidal playlist ID found in {link_or_id!r}")
    return m.group(0).lower()


def parse_duration(iso: str | None) -> int | None:
    """ISO 8601 duration like PT5M1S -> 301 seconds."""
    if not iso:
        return None
    m = DURATION_RE.match(iso)
    if not m:
        return None
    h, mi, s = m.groups()
    return int(h or 0) * 3600 + int(mi or 0) * 60 + round(float(s or 0))


@dataclass
class Track:
    source_track_id: str
    isrc: str | None
    title: str
    artist: str
    album: str | None
    duration_s: int | None


@dataclass
class Playlist:
    source_id: str
    title: str | None
    owner: str | None
    tracks: list[Track] = field(default_factory=list)
    skipped_items: int = 0  # videos or anything that is not a track


def _http_fetch(url: str, headers: dict, data: bytes | None = None) -> dict:
    for attempt in range(4):
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:  # rate limited: wait and retry
                time.sleep(float(e.headers.get("Retry-After") or 2 ** attempt))
                continue
            body = e.read()[:300].decode(errors="replace")
            raise RuntimeError(f"Tidal HTTP {e.code} for {url.split('?')[0]}: {body}") from None
    raise RuntimeError("unreachable")


class TidalClient:
    def __init__(self, client_id=None, client_secret=None, country="US", fetch=_http_fetch, min_interval_s=None):
        self.client_id = client_id or os.environ.get("TIDAL_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("TIDAL_CLIENT_SECRET")
        self.country = country
        self.fetch = fetch
        self._token = None
        self._token_expires = 0.0
        # Ramon (2026-12-11): Tidal calls must be slow. Tidal answered 429 after ~20 quick calls.
        # Every call (token included) waits until min_interval_s has passed since the previous one.
        if min_interval_s is None:
            min_interval_s = float(os.environ.get("TIDAL_MIN_INTERVAL_S", "1.5"))
        self.min_interval_s = min_interval_s
        self._last_call = 0.0
        self._pace_lock = threading.Lock()

    def _call(self, url, headers, data):
        with self._pace_lock:  # one call at a time, spaced out
            wait = self._last_call + self.min_interval_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                return self.fetch(url, headers, data)
            finally:
                self._last_call = time.monotonic()

    def token(self) -> str:
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        if not (self.client_id and self.client_secret):
            raise RuntimeError("TIDAL_CLIENT_ID and TIDAL_CLIENT_SECRET must be set")
        basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
        d = self._call(AUTH_URL, {"Authorization": f"Basic {basic}",
                                  "Content-Type": "application/x-www-form-urlencoded"},
                       b"grant_type=client_credentials")
        self._token = d["access_token"]
        self._token_expires = time.time() + float(d.get("expires_in", 3600))
        return self._token

    def get(self, path: str, **params) -> dict:
        """path may be '/playlists/..' or a links.next value (already has its own query)."""
        if "?" in path:
            path, qs = path.split("?", 1)
            params = {**dict(urllib.parse.parse_qsl(qs)), **params}
        if path.startswith("/v2/"):
            path = path[3:]
        params.setdefault("countryCode", self.country)
        url = f"{API_BASE}{path}?" + urllib.parse.urlencode(params)
        token = self.token()
        return self._call(url, {"Authorization": f"Bearer {token}",
                                "Accept": "application/vnd.api+json"}, None)

    def playlist(self, link_or_id: str) -> Playlist:
        pid = parse_playlist_id(link_or_id)
        meta = self.get(f"/playlists/{pid}", include="owners")
        attrs = meta["data"].get("attributes", {})
        owners = [o for o in meta.get("included") or [] if o.get("type") in ("users", "owners")]
        owner = owners[0].get("attributes", {}).get("username") if owners else None
        pl = Playlist(source_id=pid, title=attrs.get("name"), owner=owner)

        next_path = f"/playlists/{pid}/relationships/items"
        params = {"include": "items,items.artists,items.albums"}
        while next_path:
            doc = self.get(next_path, **params)
            params = {}  # links.next already carries include and cursor
            inc = {(x["type"], x["id"]): x for x in doc.get("included") or []}
            for ref in doc.get("data") or []:
                if ref.get("type") != "tracks":
                    pl.skipped_items += 1
                    continue
                t = inc.get(("tracks", ref["id"]))
                if not t:
                    pl.skipped_items += 1  # unavailable in this country, or removed
                    continue
                pl.tracks.append(_track(t, inc))
            next_path = (doc.get("links") or {}).get("next")
        return pl

    def search_tracks(self, query: str, limit: int = 10) -> list[Track]:
        """Text search, best match first. Works with the app-only token.

        Note: the query goes in filter[query]. The older form /searchResults/{query} returns
        400 INVALID_RESOURCE_ID (that is what failed in Chunk 2).
        """
        query = (query or "").strip()
        if not query:
            return []
        doc = self.get("/searchResults", **{"filter[query]": query,
                                            "include": "tracks,tracks.artists,tracks.albums"})
        inc = {(x["type"], x["id"]): x for x in doc.get("included") or []}
        out = []
        for res in doc.get("data") or []:
            for ref in ((res.get("relationships") or {}).get("tracks") or {}).get("data") or []:
                t = inc.get(("tracks", ref["id"]))
                if t:
                    out.append(_track(t, inc))
        return out[:limit]

    def track(self, track_id: str) -> Track:
        doc = self.get(f"/tracks/{track_id}", include="artists,albums")
        inc = {(x["type"], x["id"]): x for x in doc.get("included") or []}
        return _track(doc["data"], inc)


def _track(t: dict, inc: dict) -> Track:
    a = t.get("attributes", {})
    rel = t.get("relationships", {})
    artists = [inc.get(("artists", r["id"]), {}).get("attributes", {}).get("name")
               for r in (rel.get("artists") or {}).get("data") or []]
    albums = [inc.get(("albums", r["id"]), {}).get("attributes", {}).get("title")
              for r in (rel.get("albums") or {}).get("data") or []]
    title = a.get("title") or ""
    if a.get("version"):  # e.g. "Remastered 2011" lives in a separate field
        title = f"{title} ({a['version']})"
    return Track(
        source_track_id=str(t["id"]),
        isrc=(a.get("isrc") or None),
        title=title,
        artist=", ".join(n for n in artists if n) or "Unknown artist",
        album=next((x for x in albums if x), None),
        duration_s=parse_duration(a.get("duration")),
    )
