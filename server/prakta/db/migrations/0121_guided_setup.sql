-- 0121: the main Bot sets one Bot, plugin or skill up in a conversation of its
-- own, beside that thing's page. `setup_threads` keeps how the thing was before
-- the turn under way, `setup_changes` what a turn changed.
ALTER TABLE prakta.routing_conversations
    DROP CONSTRAINT IF EXISTS routing_conversations_place_kind_check;
ALTER TABLE prakta.routing_conversations
    ADD CONSTRAINT routing_conversations_place_kind_check
    CHECK (place_kind IN ('owner_dm', 'chat', 'agent', 'job', 'task', 'setup'));

CREATE TABLE prakta.setup_threads (
    kind             TEXT NOT NULL CHECK (kind IN ('bot', 'plugin', 'skill')),
    subject_id       TEXT NOT NULL,
    conversation_id  TEXT NOT NULL UNIQUE
                     REFERENCES prakta.routing_conversations(id) ON DELETE CASCADE,
    state            JSONB NOT NULL DEFAULT '{}',
    -- A turn is under way that may change it.
    running          BOOLEAN NOT NULL DEFAULT FALSE,
    -- A digest of what the Bot was last told about the thing.
    told             TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (kind, subject_id)
);

CREATE TABLE prakta.setup_changes (
    id               TEXT PRIMARY KEY,
    conversation_id  TEXT NOT NULL
                     REFERENCES prakta.setup_threads(conversation_id) ON DELETE CASCADE,
    at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    undone_at        TIMESTAMPTZ,
    fields           JSONB NOT NULL
);
CREATE INDEX setup_changes_conversation_idx ON prakta.setup_changes(conversation_id, at DESC);

-- Settings and secrets of a plugin a question asks the owner to fill in.
ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS fields JSONB;

-- When a task was last set to work: lists are in this order, so that finishing
-- one or looking at it moves nothing.
ALTER TABLE prakta.tasks ADD COLUMN started_at TIMESTAMPTZ;
UPDATE prakta.tasks t SET started_at = coalesce(
    (SELECT max(d.created_at) FROM prakta.routing_deliveries d
     WHERE d.conversation_id = t.id AND NOT d.mid_turn),
    t.created_at
);
ALTER TABLE prakta.tasks
    ALTER COLUMN started_at SET DEFAULT now(),
    ALTER COLUMN started_at SET NOT NULL;
CREATE INDEX tasks_started_idx ON prakta.tasks(started_at DESC, id DESC);
DROP INDEX IF EXISTS prakta.tasks_changed_idx;
