-- 0123_worker_told: what a Worker is told after its start is in its log too.

ALTER TABLE prakta.worker_events DROP CONSTRAINT IF EXISTS worker_events_type_check;
ALTER TABLE prakta.worker_events ADD CONSTRAINT worker_events_type_check
    CHECK (type IN ('said', 'thought', 'tool', 'asked', 'usage', 'ended', 'told'));
