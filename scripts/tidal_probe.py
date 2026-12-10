"""Chunk 2 throwaway probe: app-only Tidal token + one catalog search.

Reads TIDAL_CLIENT_ID and TIDAL_CLIENT_SECRET from the environment (never prints them).
Findings 2026-12-10 (app-only token, scope ''):
  works: token (expires 4 h), GET /tracks?filter[isrc]=..., GET /tracks/{id},
         GET /tracks/{id}/relationships/similarTracks (20 results)
  works: GET /playlists/{id} + /relationships/items (public, 20/page, cursor paging; all items have ISRC)
  fails: GET /searchResults/{query} -> 400 INVALID_RESOURCE_ID for every query tried
         (guess: text search now needs a user token with search.read)
Usage: python scripts/tidal_probe.py ["search text"] [--isrc ISRC] [--playlist URL_OR_ID]
"""
import base64, json, os, sys, urllib.parse, urllib.request

AUTH = "https://auth.tidal.com/v1/oauth2/token"
API = "https://openapi.tidal.com/v2"


def env(name, *fallbacks):
    for n in (name, *fallbacks):
        if os.environ.get(n):
            return os.environ[n]
    sys.exit(f"missing env var {name}")


def token():
    cid = env("TIDAL_CLIENT_ID")
    sec = env("TIDAL_CLIENT_SECRET", "TIDAL_CLIEN_SECRET")  # fallback: typo'd name
    basic = base64.b64encode(f"{cid}:{sec}".encode()).decode()
    req = urllib.request.Request(AUTH, data=b"grant_type=client_credentials",
                                 headers={"Authorization": f"Basic {basic}",
                                          "Content-Type": "application/x-www-form-urlencoded"})
    d = json.load(urllib.request.urlopen(req))
    print("token ok: type=%s expires_in=%s scope=%r" % (d.get("token_type"), d.get("expires_in"), d.get("scope")))
    return d["access_token"]


def get(tok, path, **params):
    url = f"{API}{path}?" + urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}",
                                               "Accept": "application/vnd.api+json"})
    try:
        r = urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, url, e.read()[:500].decode(errors="replace"))
        return None
    rl = {k: v for k, v in r.headers.items() if "ratelimit" in k.lower()}
    if rl:
        print("rate-limit headers:", rl)
    return json.load(r)


def show_tracks(doc):
    items = [x for x in (doc.get("included") or []) if x.get("type") == "tracks"]
    if not items and isinstance(doc.get("data"), list):
        items = [x for x in doc["data"] if x.get("type") == "tracks"]
    for t in items[:10]:
        a = t.get("attributes", {})
        print(f"  track {t['id']}: {a.get('title')!r} isrc={a.get('isrc')} duration={a.get('duration')}")
    return items


if __name__ == "__main__":
    args = sys.argv[1:]
    tok = token()
    if "--playlist" in args:
        pid = args[args.index("--playlist") + 1].rstrip("/").split("/")[-1]
        meta = get(tok, f"/playlists/{pid}", countryCode="US")
        a = meta["data"]["attributes"]
        print("playlist:", a.get("name"), "items:", a.get("numberOfItems"), "access:", a.get("accessType"))
        path, params, total, with_isrc = f"/playlists/{pid}/relationships/items", {"countryCode": "US", "include": "items"}, 0, 0
        while path:
            doc = get(tok, path, **params)
            tr = show_tracks(doc)
            total += len(tr); with_isrc += sum(1 for t in tr if t["attributes"].get("isrc"))
            nxt = (doc.get("links") or {}).get("next")
            path, params = (urllib.parse.unquote(nxt.split("?")[0]).replace("/v2", "", 1),
                            dict(urllib.parse.parse_qsl(nxt.split("?", 1)[1]))) if nxt else (None, None)
        print(f"total tracks read: {total}, with ISRC: {with_isrc}")
    elif "--isrc" in args:
        isrc = args[args.index("--isrc") + 1]
        doc = get(tok, "/tracks", **{"countryCode": "US", "filter[isrc]": isrc, "include": "artists"})
        if doc:
            show_tracks(doc)
    else:
        q = args[0] if args else "Digging the Grave Faith No More"
        doc = get(tok, f"/searchResults/{urllib.parse.quote(q)}",
                  countryCode="US", include="tracks")
        if doc:
            print("search relationships:", list(doc.get("data", {}).get("relationships", {}).keys()))
            show_tracks(doc)
