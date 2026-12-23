-- 0114_conversation_model: the model and strength picked for one
-- conversation; empty follows its Bot.

ALTER TABLE prakta.routing_conversations ADD COLUMN model TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.routing_conversations ADD COLUMN effort TEXT NOT NULL DEFAULT '';
