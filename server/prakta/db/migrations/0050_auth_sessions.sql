-- 0050_auth_sessions: web login sessions (Decision 11), owned by the auth block.
-- The cookie carries an opaque random id; only its SHA-256 is stored.

CREATE TABLE IF NOT EXISTS prakta.auth_sessions (
    id_hash     TEXT PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS auth_sessions_expires_idx ON prakta.auth_sessions(expires_at);
