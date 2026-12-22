-- 0104: remove early-schema tables that the shipping design never used.
--
-- `conversations` (0001) was superseded by `routing_conversations`;
-- `session_entries` and `persons` were early unified-event / participant
-- sketches. The read model normalises noeta records + worker_events instead.
-- All three have zero Python references and zero rows in production; no foreign
-- key points at them. Dropping them removes the misleading duplicate model.
DROP TABLE IF EXISTS prakta.session_entries;
DROP TABLE IF EXISTS prakta.conversations;
DROP TABLE IF EXISTS prakta.persons;
