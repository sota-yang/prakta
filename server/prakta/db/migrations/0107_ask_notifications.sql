-- 0107_ask_notifications: provider message identity for each ask notification.
-- The row is written only after the channel accepted the message. It remains
-- while the ask is answered/expired so duplicate button presses can still be
-- correlated; the asks row's status is the terminal state.

CREATE TABLE IF NOT EXISTS prakta.ask_notifications (
    ask_id TEXT NOT NULL REFERENCES prakta.asks(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    chat_id TEXT NOT NULL DEFAULT '',
    message_id TEXT NOT NULL DEFAULT '',
    topic_id TEXT NOT NULL DEFAULT '',
    chat_kind TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ask_id, channel)
);

CREATE INDEX IF NOT EXISTS ask_notifications_message
    ON prakta.ask_notifications (channel, chat_id, message_id);

CREATE INDEX IF NOT EXISTS ask_notifications_open_chat
    ON prakta.ask_notifications (channel, chat_id, ask_id);

-- An inbox send can commit in noeta before the routing delivery row commits.
ALTER TABLE prakta.routing_messages
    DROP CONSTRAINT IF EXISTS routing_messages_status_check;
ALTER TABLE prakta.routing_messages
    ADD CONSTRAINT routing_messages_status_check
    CHECK (status IN ('buffered', 'delivering', 'delivered', 'skipped'));
