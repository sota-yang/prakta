-- 0040_routing: the routing block's conversations, inbound message log,
-- deliveries and outbound sends. Bindings themselves are in 0001.

ALTER TABLE prakta.bindings ADD COLUMN IF NOT EXISTS chat_title TEXT NOT NULL DEFAULT '';

-- One conversation per agent x place. `id` is the session id and the noeta
-- task id of its first segment; continuations are `<id>.<n>` (segment n).
-- Owner DMs are one place per agent across every channel and the web; a job
-- conversation is keyed by its name in `chat_id`.
CREATE TABLE IF NOT EXISTS prakta.routing_conversations (
    id                  TEXT PRIMARY KEY,
    agent_id            TEXT NOT NULL,
    place_kind          TEXT NOT NULL
                        CHECK (place_kind IN ('owner_dm', 'chat', 'agent', 'job')),
    channel             TEXT NOT NULL DEFAULT '',
    chat_id             TEXT NOT NULL DEFAULT '',
    chat_title          TEXT NOT NULL DEFAULT '',
    chat_kind           TEXT NOT NULL DEFAULT 'dm' CHECK (chat_kind IN ('dm', 'group')),
    peer_agent_id       TEXT NOT NULL DEFAULT '',
    binding_id          TEXT,
    current_task_id     TEXT NOT NULL DEFAULT '',
    segment             INTEGER NOT NULL DEFAULT 0,
    -- The binding note version last given to the agent here (0: none yet).
    note_version_given  INTEGER NOT NULL DEFAULT 0,
    -- Where "post to this chat" goes for owner DMs: the last channel chat used.
    last_channel        TEXT NOT NULL DEFAULT '',
    last_chat_id        TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (agent_id, place_kind, channel, chat_id, peer_agent_id)
);

CREATE INDEX IF NOT EXISTS routing_conversations_task_idx
    ON prakta.routing_conversations(current_task_id);

-- Inbound chat messages that were routed: the dedupe key, the `at` buffer
-- and the lookup for quoted messages. Ignored messages are not stored.
CREATE TABLE IF NOT EXISTS prakta.routing_messages (
    seq             BIGINT GENERATED ALWAYS AS IDENTITY,
    channel         TEXT NOT NULL,
    chat_id         TEXT NOT NULL,
    message_id      TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    sender_id       TEXT NOT NULL DEFAULT '',
    sender_name     TEXT NOT NULL DEFAULT '',
    is_owner        BOOLEAN NOT NULL DEFAULT FALSE,
    text            TEXT NOT NULL DEFAULT '',
    reply_to_id     TEXT NOT NULL DEFAULT '',
    quoted_text     TEXT NOT NULL DEFAULT '',
    topic_id        TEXT NOT NULL DEFAULT '',
    sent_at         TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'buffered'
                    CHECK (status IN ('buffered', 'delivered', 'skipped')),
    delivery_id     BIGINT,
    received_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (channel, chat_id, message_id)
);

CREATE INDEX IF NOT EXISTS routing_messages_buffer_idx
    ON prakta.routing_messages(conversation_id, status, seq);

-- Every message Prakta put into a conversation's noeta inbox. The agent
-- tools extension reads it back by (task_id, inbox_seq) to learn what woke
-- a turn: where its replies go and whom its answer returns to.
CREATE TABLE IF NOT EXISTS prakta.routing_deliveries (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    task_id         TEXT NOT NULL,
    inbox_seq       BIGINT NOT NULL,
    cause_kind      TEXT NOT NULL
                    CHECK (cause_kind IN ('channel_message', 'owner', 'worker_session',
                                         'ask_answer', 'agent_message', 'schedule')),
    ref             TEXT NOT NULL DEFAULT '',
    mid_turn        BOOLEAN NOT NULL DEFAULT FALSE,
    speaker         JSONB NOT NULL,
    via             TEXT NOT NULL DEFAULT '',
    reply_target    JSONB,
    hop             INTEGER NOT NULL DEFAULT 0,
    answer_to       TEXT NOT NULL DEFAULT '',
    text            TEXT NOT NULL,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (task_id, inbox_seq)
);

CREATE INDEX IF NOT EXISTS routing_deliveries_conversation_idx
    ON prakta.routing_deliveries(conversation_id, id);

-- Messages sent out through a channel. `source_key` makes a turn reply
-- idempotent when noeta redelivers events after a crash.
CREATE TABLE IF NOT EXISTS prakta.routing_sends (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id     TEXT NOT NULL DEFAULT '',
    channel             TEXT NOT NULL,
    chat_id             TEXT NOT NULL,
    topic_id            TEXT NOT NULL DEFAULT '',
    reply_to_id         TEXT NOT NULL DEFAULT '',
    mention_ids         JSONB NOT NULL DEFAULT '[]'::jsonb,
    text                TEXT NOT NULL,
    origin              TEXT NOT NULL DEFAULT 'direct'
                        CHECK (origin IN ('reply', 'tool', 'direct')),
    as_owner_account    BOOLEAN NOT NULL DEFAULT FALSE,
    platform_message_id TEXT NOT NULL DEFAULT '',
    source_key          TEXT UNIQUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS routing_sends_platform_idx
    ON prakta.routing_sends(channel, chat_id, platform_message_id);
CREATE INDEX IF NOT EXISTS routing_sends_conversation_idx
    ON prakta.routing_sends(conversation_id, id);

DO $$
BEGIN
    DROP TRIGGER IF EXISTS routing_conversations_set_updated_at
        ON prakta.routing_conversations;
    CREATE TRIGGER routing_conversations_set_updated_at
        BEFORE UPDATE ON prakta.routing_conversations
        FOR EACH ROW EXECUTE FUNCTION prakta.set_updated_at();
END $$;
