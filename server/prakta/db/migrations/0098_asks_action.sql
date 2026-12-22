-- 0098_asks_action: an action ask carries an action an agent in a conversation
-- with outsiders wanted (start a worker that may write, merge a branch, change
-- a protected agent file). detail holds the action and its stored spec;
-- approving applies exactly that spec, after a restart too. Rows of the older
-- 'agent_file' source stay valid and are applied the same way.

ALTER TABLE prakta.asks DROP CONSTRAINT IF EXISTS asks_source_check;
ALTER TABLE prakta.asks
    ADD CONSTRAINT asks_source_check
    CHECK (source IN ('noeta', 'worker', 'model_failure', 'agent_file', 'agent', 'action'));
