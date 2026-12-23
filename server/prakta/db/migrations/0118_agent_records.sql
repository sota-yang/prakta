-- 0118: what Prakta knows of a Bot beside its files: whether the owner paused
-- it and, once it is deleted, whose conversations are still there to read.
CREATE TABLE prakta.agent_records (
    id          TEXT PRIMARY KEY,
    paused      BOOLEAN NOT NULL DEFAULT FALSE,
    deleted_at  TIMESTAMPTZ,
    -- As they were when it was deleted.
    name        TEXT NOT NULL DEFAULT '',
    color       TEXT,
    icon        TEXT
);
