-- What the workers block needs to re-attach a run after a server restart:
-- the engine adapter's own state (Run.state()) and the machine output
-- position of the last persisted event.
ALTER TABLE prakta.worker_sessions
    ADD COLUMN IF NOT EXISTS engine_state JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE prakta.worker_sessions
    ADD COLUMN IF NOT EXISTS last_process_id TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.worker_sessions
    ADD COLUMN IF NOT EXISTS last_line BIGINT NOT NULL DEFAULT 0;
ALTER TABLE prakta.worker_sessions
    ADD COLUMN IF NOT EXISTS stop_requested BOOLEAN NOT NULL DEFAULT FALSE;
-- The shared set_updated_at trigger (0001) is attached to this table.
ALTER TABLE prakta.worker_sessions
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
-- Unanswered ``asked`` events by ask id (canonical event JSON).
ALTER TABLE prakta.worker_sessions
    ADD COLUMN IF NOT EXISTS open_asks JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Machines, projects and branches belong to other blocks, which are reached
-- through their facades only; their ids are kept here as plain references.
ALTER TABLE prakta.worker_sessions DROP CONSTRAINT IF EXISTS worker_sessions_machine_id_fkey;
ALTER TABLE prakta.worker_sessions DROP CONSTRAINT IF EXISTS worker_sessions_project_id_fkey;
ALTER TABLE prakta.worker_sessions DROP CONSTRAINT IF EXISTS worker_sessions_branch_id_fkey;
