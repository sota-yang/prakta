-- 0046_asks: what the asks block needs beyond 0001's asks table to merge
-- its three sources (Decision 24) and answer from anywhere.

ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS session_kind TEXT NOT NULL DEFAULT 'conversation';
ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS root_task_id TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS thing_id TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS draft TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS extra_actions JSONB NOT NULL DEFAULT '[]'::jsonb;
-- The engine's request as it was asked: noeta's detail (questions, approval
-- choices) or the worker's asked event; answers are built from it.
ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS detail JSONB NOT NULL DEFAULT '{}'::jsonb;
-- Where in its session's log the ask was raised (noeta event seq or worker
-- event seq), so a timeline can place it.
ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS position BIGINT NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS asks_root_idx ON prakta.asks(root_task_id) WHERE root_task_id <> '';
