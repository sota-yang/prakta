-- 0108_topic_conversations: one chat conversation per forum topic. Existing
-- rows keep topic_id '' and therefore their original stable id and history;
-- only new topiced messages get a topic-scoped conversation.

ALTER TABLE prakta.routing_conversations
    ADD COLUMN IF NOT EXISTS topic_id TEXT NOT NULL DEFAULT '';

-- Where "post to this chat" goes for owner DMs when the last message came
-- from a thread. Chat conversations use their own topic_id.
ALTER TABLE prakta.routing_conversations
    ADD COLUMN IF NOT EXISTS last_topic_id TEXT NOT NULL DEFAULT '';

ALTER TABLE prakta.routing_conversations
    DROP CONSTRAINT IF EXISTS routing_conversations_place_key;
ALTER TABLE prakta.routing_conversations
    DROP CONSTRAINT IF EXISTS routing_conversations_agent_id_place_kind_channel_chat_id_peer_agent_id_key;
ALTER TABLE prakta.routing_conversations
    DROP CONSTRAINT IF EXISTS routing_conversations_agent_id_place_kind_channel_chat_id_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'routing_conversations_place_key'
    ) THEN
        ALTER TABLE prakta.routing_conversations
            ADD CONSTRAINT routing_conversations_place_key
            UNIQUE (agent_id, place_kind, channel, chat_id, peer_agent_id, outsider, topic_id);
    END IF;
END $$;
