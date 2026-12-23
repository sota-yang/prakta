-- 0116: what a task produced for the owner to look at. The files lie under
-- `<data dir>/outputs/<id>/<version>`; code changes are read from the branch
-- and have no row.
CREATE TABLE prakta.outputs (
    id          TEXT PRIMARY KEY,
    -- The conversation it belongs to, or the Worker session the owner started.
    session_id  TEXT NOT NULL,
    title       TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX outputs_session_idx ON prakta.outputs(session_id, updated_at DESC);

CREATE TABLE prakta.output_versions (
    output_id     TEXT NOT NULL REFERENCES prakta.outputs(id) ON DELETE CASCADE,
    version       INTEGER NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('text', 'page', 'image', 'file')),
    -- The file or folder as it was handed over, and the file to open in it.
    name          TEXT NOT NULL,
    entry         TEXT NOT NULL,
    size          BIGINT NOT NULL,
    -- `{kind: agent|worker|owner, id}`, and the session it was handed over from.
    made_by       JSONB NOT NULL,
    made_in       TEXT NOT NULL DEFAULT '',
    -- The older version this one brought back.
    from_version  INTEGER,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (output_id, version)
);
