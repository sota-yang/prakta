-- 0109_session_reads: when the owner last read each session (conversation or
-- worker run). A NULL read_at means the owner marked it unread. The '*' row
-- is the cutoff for sessions with no row of their own: anything last active
-- before this migration ran counts as read, so the upgrade shows no unread.

CREATE TABLE IF NOT EXISTS prakta.session_reads (
    session_id TEXT PRIMARY KEY,
    read_at TIMESTAMPTZ NULL
);

INSERT INTO prakta.session_reads (session_id, read_at)
VALUES ('*', now())
ON CONFLICT (session_id) DO NOTHING;
