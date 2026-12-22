-- 0095_routing_outsider_agent_conversations: an agent-to-agent conversation
-- may be an outsider one. A "tell agent" sent from a conversation with
-- outsiders goes into the pair's outsider conversation, kept apart from the
-- owner-only one, so the outsiders' words never run with the owner's reach.
-- Chat conversations are outsider ones by their place kind alone.

ALTER TABLE prakta.routing_conversations
    ADD COLUMN IF NOT EXISTS outsider BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE prakta.routing_conversations
    DROP CONSTRAINT IF EXISTS routing_conversations_agent_id_place_kind_channel_chat_id_p_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'routing_conversations_place_key'
    ) THEN
        ALTER TABLE prakta.routing_conversations
            ADD CONSTRAINT routing_conversations_place_key
            UNIQUE (agent_id, place_kind, channel, chat_id, peer_agent_id, outsider);
    END IF;
END $$;
