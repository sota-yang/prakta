-- 0080_agent_file_change: Decision 13 asks for an outside-chat agent's edit to
-- another agent's SOUL.md or to USER.md. The row carries path/content in
-- detail; answering applies the change through the agents block.

ALTER TABLE prakta.asks DROP CONSTRAINT IF EXISTS asks_source_check;
ALTER TABLE prakta.asks
    ADD CONSTRAINT asks_source_check
    CHECK (source IN ('noeta', 'worker', 'model_failure', 'agent_file'));
