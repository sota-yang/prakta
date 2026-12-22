-- 0102: web_task — the owner's independent web tasks. One agent can have many
-- web_task conversations (fresh context, own title) alongside the single
-- permanent owner_dm that is shared with the channel DMs.
ALTER TABLE prakta.routing_conversations
    DROP CONSTRAINT IF EXISTS routing_conversations_place_kind_check;

ALTER TABLE prakta.routing_conversations
    ADD CONSTRAINT routing_conversations_place_kind_check
    CHECK (place_kind IN ('owner_dm', 'chat', 'agent', 'job', 'web_task'));
