-- 0105: deliver the built-in weekly review into the reviewer's owner DM.
-- Only the untouched default target changes; an owner-chosen destination stays.
UPDATE prakta.schedules
SET target_session_id = 'dm-review', updated_at = now()
WHERE id = 'sch-weekly-review' AND target_session_id = '';
