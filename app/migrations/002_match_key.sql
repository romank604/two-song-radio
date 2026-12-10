-- Normalised "artist|title" used to find the same song across versions (Chunk 5).
ALTER TABLE recordings ADD COLUMN match_key TEXT;
CREATE INDEX recordings_match_key ON recordings(match_key);
