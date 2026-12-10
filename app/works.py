"""Decide which recordings are the same song ("work").

Rule 1: same ISRC = same work.
Rule 2 (fallback): same normalised first artist + normalised title, and durations within 3 seconds.
Normalising strips accents, punctuation, "feat." credits and version tags that don't change the song
(remaster, mono/stereo, single/album version, deluxe, bonus track). Tags that DO change the song
(live, remix, acoustic, demo, instrumental) are kept, so those stay separate works.
The 3-second window also keeps radio edits and extended mixes apart when their length differs.
"""
import re
import sqlite3
import unicodedata

DURATION_TOLERANCE_S = 3

# A bracketed or dash-separated suffix made only of neutral words, e.g. "(Remastered 2011)", "- Single Version".
_NEUTRAL_WORDS = {"remaster", "remastered", "mono", "stereo", "single", "album", "lp", "original", "explicit",
                  "clean", "deluxe", "bonus", "track", "version", "edition", "mix", "digital", "digitally", "the"}
# "(feat. X)", "[with X]" anywhere, or a bare "feat. X" to the end. A bare "with" is a normal word ("Stuck With You").
_FEAT = re.compile(r"\s*[\(\[]\s*(feat\.?|ft\.?|featuring|with)\s[^\)\]]*[\)\]]|\s+(feat\.|ft\.|featuring)\s.*$", re.I)
_BRACKETS = re.compile(r"\s*[\(\[]([^\)\]]*)[\)\]]")
_DASH_SUFFIX = re.compile(r"\s+-\s+(.*)$")


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def _is_neutral(tag: str) -> bool:
    words = re.findall(r"[a-z]+", _ascii(tag))  # digits (years) are ignored
    return bool(words) and all(w in _NEUTRAL_WORDS for w in words)


def _squash(s: str) -> str:
    s = _ascii(s).replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", "", s)  # "Guns N' Roses" == "Guns N Roses"
    return re.sub(r"\s+", " ", s).strip()


def normalise_title(title: str) -> str:
    t = _FEAT.sub("", title or "")
    t = _BRACKETS.sub(lambda m: "" if _is_neutral(m.group(1)) else f" {m.group(1)}", t)
    m = _DASH_SUFFIX.search(t)
    if m and _is_neutral(m.group(1)):
        t = t[: m.start()]
    return _squash(t)


def normalise_artist(artist: str) -> str:
    first = (artist or "").split(", ")[0]  # importer joins multiple artists with ", "
    first = re.split(r"\s+(feat\.?|ft\.?|featuring)\s+", first, flags=re.I)[0]
    s = _squash(first)
    return s[4:] if s.startswith("the ") else s


def match_key(artist: str, title: str) -> str:
    return f"{normalise_artist(artist)}|{normalise_title(title)}"


def find_work(conn: sqlite3.Connection, isrc: str | None, key: str, duration_s: int | None) -> int | None:
    """Existing work for a new recording, or None."""
    if isrc:
        hit = conn.execute("SELECT work_id FROM recordings WHERE isrc=? ORDER BY work_id LIMIT 1", (isrc,)).fetchone()
        if hit:
            return hit[0]
    if duration_s is None or key.startswith("|") or key.endswith("|"):
        return None  # not enough to match on safely
    hit = conn.execute(
        "SELECT work_id FROM recordings WHERE match_key=? AND duration_s BETWEEN ? AND ? "
        "ORDER BY abs(duration_s - ?), work_id LIMIT 1",
        (key, duration_s - DURATION_TOLERANCE_S, duration_s + DURATION_TOLERANCE_S, duration_s)).fetchone()
    return hit[0] if hit else None


def collapse_all(conn: sqlite3.Connection) -> dict:
    """Re-check every stored recording and merge works that the rules say are one song.

    Safe to run any time (idempotent). Fills match_key where missing. The lowest work ID survives.
    Returns counts: {'keys_filled', 'merged_works'}.
    """
    with conn:
        rows = conn.execute("SELECT id, work_id, isrc, artist, title, duration_s, match_key FROM recordings").fetchall()
        filled = 0
        for r in rows:
            k = match_key(r["artist"], r["title"])
            if k != r["match_key"]:
                conn.execute("UPDATE recordings SET match_key=? WHERE id=?", (k, r["id"]))
                filled += 1

        parent: dict[int, int] = {}

        def find(w):
            parent.setdefault(w, w)
            while parent[w] != w:
                parent[w] = parent[parent[w]]
                w = parent[w]
            return w

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)

        recs = conn.execute("SELECT work_id, isrc, match_key, duration_s FROM recordings").fetchall()
        by_isrc: dict[str, int] = {}
        by_key: dict[str, list] = {}
        for r in recs:
            find(r["work_id"])
            if r["isrc"]:
                if r["isrc"] in by_isrc:
                    union(by_isrc[r["isrc"]], r["work_id"])
                else:
                    by_isrc[r["isrc"]] = r["work_id"]
            k = r["match_key"]
            if r["duration_s"] is not None and not (k.startswith("|") or k.endswith("|")):
                by_key.setdefault(k, []).append((r["duration_s"], r["work_id"]))
        for group in by_key.values():
            group.sort()
            for (d1, w1), (d2, w2) in zip(group, group[1:]):
                if d2 - d1 <= DURATION_TOLERANCE_S:  # chained: 200,203,206 all merge (accepted)
                    union(w1, w2)

        merged = 0
        for w in list(parent):
            root = find(w)
            if root != w:
                conn.execute("UPDATE recordings SET work_id=? WHERE work_id=?", (root, w))
                conn.execute("UPDATE playlist_items SET work_id=? WHERE work_id=?", (root, w))
                conn.execute("DELETE FROM works WHERE id=?", (w,))
                merged += 1
    return {"keys_filled": filled, "merged_works": merged}
