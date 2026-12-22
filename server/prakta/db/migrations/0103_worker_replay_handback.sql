-- 0103: restart-safe worker event replay and durable hand-back.
--
-- The restart watermark is the last fully-read spool line, but one output
-- line can emit several unified events. Resuming overlaps the last line and
-- re-parses it; these identity columns make the replay idempotent. The unique
-- index is partial: events not tied to a machine line (process_id/source_line
-- absent) keep the old append-only behaviour.
ALTER TABLE prakta.worker_events
    ADD COLUMN IF NOT EXISTS process_id  TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS source_line BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS line_seq    INTEGER NOT NULL DEFAULT 0;

CREATE UNIQUE INDEX IF NOT EXISTS worker_events_line_identity_ux
    ON prakta.worker_events (run_id, process_id, source_line, line_seq)
    WHERE source_line > 0 AND process_id <> '';

-- A terminal session's hand-back to its parent conversation is confirmed once
-- the delivery is recorded; startup reconciles sessions left unconfirmed.
ALTER TABLE prakta.worker_sessions
    ADD COLUMN IF NOT EXISTS handback_at TIMESTAMPTZ;
