-- 0091_agent_asks: an agent's question to the owner is its own ask source.
-- The task does not park on it; the answer goes into the conversation as a
-- message, so these rows never come from (or expire with) noeta's pending tree.

ALTER TABLE prakta.asks DROP CONSTRAINT IF EXISTS asks_source_check;
ALTER TABLE prakta.asks
    ADD CONSTRAINT asks_source_check
    CHECK (source IN ('noeta', 'worker', 'model_failure', 'agent_file', 'agent'));
