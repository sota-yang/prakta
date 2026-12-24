-- 0115: a task is a conversation of its own, whoever opened it. `tasks` keeps
-- what was asked, where the result is also told, the owner's marks, and a copy
-- of the state the things block derives, for listing and searching.
ALTER TABLE prakta.routing_conversations
    DROP CONSTRAINT IF EXISTS routing_conversations_place_kind_check;
UPDATE prakta.routing_conversations SET place_kind = 'task' WHERE place_kind = 'web_task';
ALTER TABLE prakta.routing_conversations
    ADD CONSTRAINT routing_conversations_place_kind_check
    CHECK (place_kind IN ('owner_dm', 'chat', 'agent', 'job', 'task'));

CREATE TABLE prakta.tasks (
    id           TEXT PRIMARY KEY
                 REFERENCES prakta.routing_conversations(id) ON DELETE CASCADE,
    title        TEXT NOT NULL DEFAULT '',
    goal         TEXT NOT NULL DEFAULT '',
    agent_id     TEXT NOT NULL,
    project_id   TEXT NOT NULL DEFAULT '',
    -- The conversation it was asked for in and the message that asked, as
    -- routing answers it; empty when the owner opened it in the shell.
    asked_in     TEXT NOT NULL DEFAULT '',
    asked_from   JSONB,
    rule_id      TEXT NOT NULL DEFAULT '',
    state        TEXT NOT NULL DEFAULT 'running'
                 CHECK (state IN ('waiting', 'running', 'done')),
    result       TEXT NOT NULL DEFAULT '',
    done_at      TIMESTAMPTZ,
    -- When the state last changed.
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    pinned       BOOLEAN NOT NULL DEFAULT FALSE,
    archived_at  TIMESTAMPTZ,
    seen_at      TIMESTAMPTZ,
    reported_at  TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX tasks_changed_idx ON prakta.tasks(changed_at DESC, id DESC);

INSERT INTO prakta.tasks (id, title, agent_id, state, created_at, changed_at, seen_at)
    SELECT id, chat_title, agent_id, 'done', created_at, updated_at, updated_at
    FROM prakta.routing_conversations WHERE place_kind = 'task';

-- What a conversation is told with its next message, without being woken.
CREATE TABLE prakta.routing_notes (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id  TEXT NOT NULL
                     REFERENCES prakta.routing_conversations(id) ON DELETE CASCADE,
    text             TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX routing_notes_conversation_idx ON prakta.routing_notes(conversation_id, id);

ALTER TABLE prakta.turn_causes DROP CONSTRAINT IF EXISTS turn_causes_cause_kind_check;
ALTER TABLE prakta.turn_causes ADD CONSTRAINT turn_causes_cause_kind_check
    CHECK (cause_kind IN ('channel_message', 'owner', 'worker_session', 'ask_answer',
                          'agent_message', 'schedule', 'task'));
ALTER TABLE prakta.routing_deliveries DROP CONSTRAINT IF EXISTS routing_deliveries_cause_kind_check;
ALTER TABLE prakta.routing_deliveries ADD CONSTRAINT routing_deliveries_cause_kind_check
    CHECK (cause_kind IN ('channel_message', 'owner', 'worker_session', 'ask_answer',
                          'agent_message', 'schedule', 'task'));
