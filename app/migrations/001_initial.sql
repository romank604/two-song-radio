-- Core tables for the MVP (minimum viable product).
-- A "work" is one song, independent of which release/recording it came from.
CREATE TABLE works (
    id          INTEGER PRIMARY KEY,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- A recording as one music service knows it. Many recordings can map to one work.
CREATE TABLE recordings (
    id               INTEGER PRIMARY KEY,
    work_id          INTEGER NOT NULL REFERENCES works(id),
    isrc             TEXT,
    artist           TEXT NOT NULL,
    title            TEXT NOT NULL,
    album            TEXT,
    duration_s       INTEGER,
    source           TEXT NOT NULL,          -- e.g. 'tidal'
    source_track_id  TEXT NOT NULL,
    UNIQUE (source, source_track_id)
);
CREATE INDEX recordings_isrc ON recordings(isrc);
CREATE INDEX recordings_work ON recordings(work_id);

CREATE TABLE playlists (
    id           INTEGER PRIMARY KEY,
    source       TEXT NOT NULL,
    source_id    TEXT NOT NULL,
    title        TEXT,
    owner        TEXT,
    size         INTEGER NOT NULL DEFAULT 0,
    imported_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (source, source_id)
);

CREATE TABLE playlist_items (
    playlist_id   INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    position      INTEGER NOT NULL,
    work_id       INTEGER NOT NULL REFERENCES works(id),
    recording_id  INTEGER REFERENCES recordings(id),
    PRIMARY KEY (playlist_id, position)
);
CREATE INDEX playlist_items_work ON playlist_items(work_id);

-- Silent log. payload is JSON text.
CREATE TABLE events (
    id          INTEGER PRIMARY KEY,
    ts          TEXT NOT NULL DEFAULT (datetime('now')),
    session_id  TEXT,
    kind        TEXT NOT NULL,               -- submit | shown | pick | export | hinge
    payload     TEXT
);
CREATE INDEX events_kind_ts ON events(kind, ts);
