-- 0051_live_outbox: live payloads too large for pg_notify (Decision 5), owned
-- by the live block. The notification carries only the row id; rows are
-- written in the publisher's transaction and pruned after a while.

CREATE TABLE IF NOT EXISTS prakta.live_outbox (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    topic       TEXT NOT NULL,
    op          TEXT NOT NULL,
    data        JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS live_outbox_created_idx ON prakta.live_outbox(created_at);
