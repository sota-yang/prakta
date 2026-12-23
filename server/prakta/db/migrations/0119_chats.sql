-- 0119: what Bots' chats with other people show their owner.
ALTER TABLE prakta.routing_messages
    -- It called the Bot, unlike chatter it only gets as background.
    ADD COLUMN asked BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX routing_messages_asked_idx
    ON prakta.routing_messages(conversation_id, received_at) WHERE asked AND NOT is_owner;

-- An answer the person who asked seems unhappy with, until the owner or the
-- person settles it.
CREATE TABLE prakta.chat_missed (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    agent_id         TEXT NOT NULL,
    conversation_id  TEXT NOT NULL,
    sender_id        TEXT NOT NULL,
    who              TEXT NOT NULL,
    question         TEXT NOT NULL,
    why              TEXT NOT NULL,
    at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (conversation_id, sender_id)
);
CREATE INDEX chat_missed_agent_idx ON prakta.chat_missed(agent_id, at DESC);

-- What each person asked about on a day, in the owner's time zone.
CREATE TABLE prakta.chat_topics (
    agent_id         TEXT NOT NULL,
    day              DATE NOT NULL,
    conversation_id  TEXT NOT NULL,
    sender_id        TEXT NOT NULL,
    topic            TEXT NOT NULL,
    PRIMARY KEY (agent_id, day, conversation_id, sender_id)
);
