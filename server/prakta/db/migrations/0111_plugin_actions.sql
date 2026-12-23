-- 0111_plugin_actions: what a Bot may use of a plugin, what a plugin's
-- actions did and what it reported.

-- Which plugin, and which of its actions, a Bot may use. No row means the
-- plugin is on and the action follows its manifest. action '' is the plugin
-- as a whole.
CREATE TABLE prakta.agent_grants (
    agent_id    TEXT NOT NULL,
    plugin      TEXT NOT NULL,
    action      TEXT NOT NULL DEFAULT '',
    mode        TEXT NOT NULL CHECK (mode IN ('off', 'ask', 'allow')),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (agent_id, plugin, action)
);

CREATE TABLE prakta.agent_skills_off (
    agent_id    TEXT NOT NULL,
    skill       TEXT NOT NULL,
    PRIMARY KEY (agent_id, skill)
);

-- A Bot's own values of a plugin's `scope: bot` fields.
CREATE TABLE prakta.agent_plugin_settings (
    agent_id     TEXT NOT NULL,
    plugin_name  TEXT NOT NULL,
    key          TEXT NOT NULL,
    value        JSONB NOT NULL,
    PRIMARY KEY (agent_id, plugin_name, key)
);

CREATE TABLE prakta.action_runs (
    id           TEXT PRIMARY KEY,
    plugin       TEXT NOT NULL,
    action       TEXT NOT NULL,
    input        JSONB NOT NULL DEFAULT '{}',
    caller       TEXT NOT NULL CHECK (caller IN ('owner', 'bot')),
    agent_id     TEXT NOT NULL DEFAULT '',
    session_id   TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL CHECK (status IN ('running', 'done', 'failed')),
    text         TEXT NOT NULL DEFAULT '',
    shape        JSONB,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ
);
CREATE INDEX action_runs_by_session ON prakta.action_runs (session_id, created_at);

-- One row per occurrence a plugin reported, so repeating a key does nothing.
CREATE TABLE prakta.plugin_events (
    plugin  TEXT NOT NULL,
    event   TEXT NOT NULL,
    key     TEXT NOT NULL,
    text    TEXT NOT NULL DEFAULT '',
    data    JSONB NOT NULL DEFAULT '{}',
    at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (plugin, event, key)
);
