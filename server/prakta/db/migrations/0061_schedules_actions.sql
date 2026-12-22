-- 0061_schedules_actions: what a schedule does and what its runs produced,
-- owned by the schedules block. A schedule either sends `message` to its agent
-- (kind 'message') or runs a plugin job (kind 'job').

ALTER TABLE prakta.schedules ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'message';
ALTER TABLE prakta.schedules ADD COLUMN IF NOT EXISTS message TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.schedules ADD COLUMN IF NOT EXISTS last_result TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.schedules
    ADD COLUMN IF NOT EXISTS session_ids JSONB NOT NULL DEFAULT '[]'::jsonb;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'schedules_kind_check'
    ) THEN
        ALTER TABLE prakta.schedules
            ADD CONSTRAINT schedules_kind_check CHECK (kind IN ('message', 'job'));
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS schedules_plugin_idx ON prakta.schedules(plugin_name);
