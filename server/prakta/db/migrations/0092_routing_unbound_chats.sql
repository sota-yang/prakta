-- 0092_routing_unbound_chats: chats routing saw a message from without a
-- binding (ignored, or the owner's @ that reached the assistant), one row
-- per chat, so the shell can offer to bind them. Listing skips chats that
-- have a binding since.

CREATE TABLE IF NOT EXISTS prakta.routing_unbound_chats (
    channel             TEXT NOT NULL,
    chat_id             TEXT NOT NULL,
    chat_title          TEXT NOT NULL DEFAULT '',
    chat_kind           TEXT NOT NULL DEFAULT 'group' CHECK (chat_kind IN ('dm', 'group')),
    last_sender_id      TEXT NOT NULL DEFAULT '',
    last_sender_name    TEXT NOT NULL DEFAULT '',
    last_sender_owner   BOOLEAN NOT NULL DEFAULT FALSE,
    last_seen_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (channel, chat_id)
);

CREATE INDEX IF NOT EXISTS routing_unbound_chats_seen_idx
    ON prakta.routing_unbound_chats(last_seen_at DESC);
