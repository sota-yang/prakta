-- 0112_event_rules: a schedule can wait for something a plugin reports
-- instead of a time, and a run cut off by a restart is a state of its own.

ALTER TABLE prakta.schedules ADD COLUMN event TEXT NOT NULL DEFAULT '';
-- When an event rule fired in the last hour.
ALTER TABLE prakta.schedules ADD COLUMN fired_at TIMESTAMPTZ[] NOT NULL DEFAULT '{}';

ALTER TABLE prakta.schedules DROP CONSTRAINT schedules_kind_check;
ALTER TABLE prakta.schedules
    ADD CONSTRAINT schedules_kind_check CHECK (kind IN ('message', 'job', 'event'));
ALTER TABLE prakta.schedules DROP CONSTRAINT schedules_last_status_check;
ALTER TABLE prakta.schedules ADD CONSTRAINT schedules_last_status_check
    CHECK (last_status IN ('', 'ok', 'error', 'running', 'interrupted'));

CREATE INDEX schedules_event_idx ON prakta.schedules (event) WHERE event <> '';
