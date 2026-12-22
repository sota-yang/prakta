-- 0045_things: the edges a thing is the closure over (Decision 22).
-- A turn cause, a session start and an ask each point at the root they
-- were attributed to when written; `thing_id` is that root's thing id and
-- the `things` row exists once something was started, told or asked
-- from the root.

ALTER TABLE prakta.turn_causes ADD COLUMN IF NOT EXISTS mid_turn BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE prakta.turn_causes ADD COLUMN IF NOT EXISTS text TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.turn_causes ADD COLUMN IF NOT EXISTS speaker JSONB;

-- One cause per delivered inbox message.
CREATE UNIQUE INDEX IF NOT EXISTS turn_causes_inbox_idx
    ON prakta.turn_causes(task_id, turn_seq) WHERE task_id <> '' AND turn_seq > 0;
CREATE INDEX IF NOT EXISTS turn_causes_open_idx
    ON prakta.turn_causes(session_id, id) WHERE NOT mid_turn;

-- What started each conversation and worker session.
CREATE TABLE IF NOT EXISTS prakta.thing_starts (
    session_id      TEXT NOT NULL,
    session_kind    TEXT NOT NULL CHECK (session_kind IN ('conversation', 'worker')),
    started_by      TEXT NOT NULL
                    CHECK (started_by IN ('channel_message', 'owner', 'conversation_turn',
                                          'terminal', 'schedule')),
    ref             TEXT NOT NULL DEFAULT '',
    from_session_id TEXT NOT NULL DEFAULT '',
    task_id         TEXT NOT NULL DEFAULT '',
    call_id         TEXT NOT NULL DEFAULT '',
    parent_cause_id BIGINT,
    root_id         TEXT NOT NULL DEFAULT '',
    thing_id        TEXT NOT NULL DEFAULT '',
    text            TEXT NOT NULL DEFAULT '',
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_id, session_kind)
);

CREATE INDEX IF NOT EXISTS thing_starts_thing_idx ON prakta.thing_starts(thing_id);
CREATE INDEX IF NOT EXISTS thing_starts_call_idx
    ON prakta.thing_starts(task_id, call_id) WHERE call_id <> '';
CREATE INDEX IF NOT EXISTS thing_starts_from_idx ON prakta.thing_starts(from_session_id);

-- Asks as thing members: an open one makes its thing `waiting`.
CREATE TABLE IF NOT EXISTS prakta.thing_asks (
    ask_id          TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    session_kind    TEXT NOT NULL CHECK (session_kind IN ('conversation', 'worker')),
    parent_cause_id BIGINT,
    root_id         TEXT NOT NULL DEFAULT '',
    thing_id        TEXT NOT NULL DEFAULT '',
    open            BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at       TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS thing_asks_thing_idx ON prakta.thing_asks(thing_id);

-- The last derived values, so lists and "done today" need no full recompute.
ALTER TABLE prakta.things ADD COLUMN IF NOT EXISTS result TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.things ADD COLUMN IF NOT EXISTS root_session_kind TEXT NOT NULL DEFAULT 'conversation';
