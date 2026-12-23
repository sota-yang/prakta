-- 0117: which conversation used or wrote which memory. The memories themselves
-- are files under `agents/<id>/memory`.
CREATE TABLE prakta.memory_uses (
    agent_id    TEXT NOT NULL,
    file        TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    how         TEXT NOT NULL CHECK (how IN ('used', 'written')),
    at          TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (agent_id, file, session_id, how)
);
CREATE INDEX memory_uses_session_idx ON prakta.memory_uses(session_id);
