-- 0001_init: Prakta's own schema (Decision 1).
-- noeta keeps its tables in schema `noeta`; everything here is Prakta's.
-- Idempotent: the runner applies each file once inside a transaction and
-- records it in prakta.schema_version. This file is written defensively so
-- a partially-manual run still converges.

CREATE SCHEMA IF NOT EXISTS prakta;

-- ---------------------------------------------------------------- machines

CREATE TABLE IF NOT EXISTS prakta.machines (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    token_hash          TEXT NOT NULL UNIQUE,
    daemon_version      TEXT NOT NULL DEFAULT '',
    protocol_version    INTEGER NOT NULL DEFAULT 1,
    projects_dir        TEXT NOT NULL DEFAULT '',
    claude_config_dir   TEXT NOT NULL DEFAULT '',
    os                  TEXT NOT NULL DEFAULT '',
    arch                TEXT NOT NULL DEFAULT '',
    info                JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_main             BOOLEAN NOT NULL DEFAULT FALSE,
    enabled             BOOLEAN NOT NULL DEFAULT TRUE,
    last_seen           TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Pending/issued join tokens (Decision 3). The plaintext token is shown to
-- the owner once; only its SHA-256 hash is stored.
CREATE TABLE IF NOT EXISTS prakta.join_tokens (
    token_hash  TEXT PRIMARY KEY,
    label       TEXT NOT NULL DEFAULT '',
    machine_id  TEXT REFERENCES prakta.machines(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ,
    used_at     TIMESTAMPTZ
);

-- ------------------------------------------------------------- projects

CREATE TABLE IF NOT EXISTS prakta.projects (
    id              TEXT PRIMARY KEY,
    machine_id      TEXT NOT NULL REFERENCES prakta.machines(id) ON DELETE RESTRICT,
    name            TEXT NOT NULL DEFAULT '',
    path            TEXT NOT NULL DEFAULT '',
    remote_url      TEXT NOT NULL DEFAULT '',
    default_branch  TEXT NOT NULL DEFAULT 'main',
    check_command   TEXT NOT NULL DEFAULT '',
    tier            TEXT NOT NULL DEFAULT 'active' CHECK (tier IN ('active', 'quiet')),
    last_active_at  TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS projects_machine_idx ON prakta.projects(machine_id);

CREATE TABLE IF NOT EXISTS prakta.branches (
    id              TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES prakta.projects(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    worktree_path   TEXT NOT NULL DEFAULT '',
    base_branch     TEXT NOT NULL DEFAULT 'main',
    base_sha        TEXT NOT NULL DEFAULT '',
    head_sha        TEXT NOT NULL DEFAULT '',
    dirty           BOOLEAN NOT NULL DEFAULT FALSE,
    listed_as       TEXT NOT NULL DEFAULT 'idle' CHECK (listed_as IN ('live', 'idle')),
    last_active_at  TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE INDEX IF NOT EXISTS branches_project_idx ON prakta.branches(project_id);

CREATE TABLE IF NOT EXISTS prakta.pull_requests (
    id              TEXT PRIMARY KEY,
    branch_id       TEXT NOT NULL REFERENCES prakta.branches(id) ON DELETE CASCADE,
    project_id      TEXT NOT NULL REFERENCES prakta.projects(id) ON DELETE CASCADE,
    number          INTEGER NOT NULL,
    url             TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL DEFAULT '',
    state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'merged', 'closed', 'draft')),
    checks_state    TEXT NOT NULL DEFAULT 'unknown'
                    CHECK (checks_state IN ('unknown', 'running', 'passed', 'failed')),
    merge_commit    TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, number)
);

-- ------------------------------------------------------------- people

CREATE TABLE IF NOT EXISTS prakta.persons (
    id              TEXT PRIMARY KEY,
    channel         TEXT NOT NULL,
    external_id     TEXT NOT NULL,
    display_name    TEXT NOT NULL DEFAULT '',
    is_bot          BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (channel, external_id)
);

-- ---------------------------------------------------------- conversations

-- A Prakta conversation maps to one noeta task tree (current_task_id tracks
-- continuations `<id>.2`). `place` is the shared Place vocabulary as JSONB.
CREATE TABLE IF NOT EXISTS prakta.conversations (
    id                  TEXT PRIMARY KEY,
    current_task_id     TEXT NOT NULL DEFAULT '',
    agent_id            TEXT NOT NULL,
    kind                TEXT NOT NULL DEFAULT 'dm'
                        CHECK (kind IN ('dm', 'chat', 'job')),
    place               JSONB NOT NULL DEFAULT '{"kind":"web"}'::jsonb,
    title               TEXT NOT NULL DEFAULT '',
    channel             TEXT NOT NULL DEFAULT '',
    chat_id             TEXT NOT NULL DEFAULT '',
    topic_id            TEXT NOT NULL DEFAULT '',
    binding_id          TEXT,
    machine_id          TEXT REFERENCES prakta.machines(id) ON DELETE SET NULL,
    state               TEXT NOT NULL DEFAULT 'idle'
                        CHECK (state IN ('idle', 'run', 'wait', 'done')),
    state_text          TEXT NOT NULL DEFAULT '',
    started_by          JSONB NOT NULL DEFAULT '{"kind":"owner"}'::jsonb,
    parent_id           TEXT,
    parent_kind         TEXT CHECK (parent_kind IN ('conversation', 'worker')),
    thing_id            TEXT,
    last_seq            BIGINT NOT NULL DEFAULT 0,
    last_activity_at    TIMESTAMPTZ,
    archived            BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS conversations_agent_idx ON prakta.conversations(agent_id);
CREATE INDEX IF NOT EXISTS conversations_channel_chat_idx
    ON prakta.conversations(channel, chat_id);
CREATE INDEX IF NOT EXISTS conversations_state_idx ON prakta.conversations(state);
CREATE INDEX IF NOT EXISTS conversations_thing_idx ON prakta.conversations(thing_id);
CREATE INDEX IF NOT EXISTS conversations_parent_idx
    ON prakta.conversations(parent_kind, parent_id);

-- The shell-facing ordered entry log (SessionEntry vocabulary). Worker runs
-- keep their own worker_events; cross-session handoff rows live here too.
CREATE TABLE IF NOT EXISTS prakta.session_entries (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id      TEXT NOT NULL,
    seq             BIGINT NOT NULL,
    at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    speaker         JSONB NOT NULL,
    kind            TEXT NOT NULL
                    CHECK (kind IN ('message', 'tool', 'ask', 'note', 'handoff')),
    text            TEXT NOT NULL DEFAULT '',
    side_talk       BOOLEAN NOT NULL DEFAULT FALSE,
    tool            JSONB,
    ask_id          TEXT NOT NULL DEFAULT '',
    quote           TEXT NOT NULL DEFAULT '',
    mentions        JSONB NOT NULL DEFAULT '[]'::jsonb,
    signature       JSONB,
    UNIQUE (session_id, seq)
);

CREATE INDEX IF NOT EXISTS session_entries_session_idx
    ON prakta.session_entries(session_id, seq);
CREATE INDEX IF NOT EXISTS session_entries_ask_idx ON prakta.session_entries(ask_id)
    WHERE ask_id <> '';

-- --------------------------------------------------------- worker sessions

CREATE TABLE IF NOT EXISTS prakta.worker_sessions (
    id                  TEXT PRIMARY KEY,
    run_id              TEXT NOT NULL UNIQUE,
    worker              TEXT NOT NULL,
    machine_id          TEXT REFERENCES prakta.machines(id) ON DELETE SET NULL,
    project_id          TEXT REFERENCES prakta.projects(id) ON DELETE SET NULL,
    branch_id           TEXT REFERENCES prakta.branches(id) ON DELETE SET NULL,
    branch              TEXT NOT NULL DEFAULT '',
    cwd                 TEXT NOT NULL DEFAULT '',
    title               TEXT NOT NULL DEFAULT '',
    model               TEXT NOT NULL DEFAULT '',
    effort              TEXT NOT NULL DEFAULT '',
    read_only           BOOLEAN NOT NULL DEFAULT FALSE,
    engine_session_id   TEXT NOT NULL DEFAULT '',
    state               TEXT NOT NULL DEFAULT 'running'
                        CHECK (state IN ('running', 'waiting', 'done', 'failed',
                                         'cancelled', 'interrupted')),
    state_text          TEXT NOT NULL DEFAULT '',
    started_by          JSONB NOT NULL DEFAULT '{"kind":"owner"}'::jsonb,
    parent_id           TEXT NOT NULL DEFAULT '',
    parent_kind         TEXT NOT NULL DEFAULT ''
                        CHECK (parent_kind IN ('', 'conversation', 'worker')),
    thing_id            TEXT,
    report              JSONB NOT NULL DEFAULT '[]'::jsonb,
    final_text          TEXT NOT NULL DEFAULT '',
    failure             TEXT CHECK (failure IS NULL OR failure IN
                        ('auth_expired', 'quota', 'interrupted', 'error')),
    message             TEXT NOT NULL DEFAULT '',
    pid                 BIGINT,
    started_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at            TIMESTAMPTZ,
    last_activity_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS worker_sessions_machine_idx
    ON prakta.worker_sessions(machine_id);
CREATE INDEX IF NOT EXISTS worker_sessions_project_idx
    ON prakta.worker_sessions(project_id);
CREATE INDEX IF NOT EXISTS worker_sessions_state_idx ON prakta.worker_sessions(state);
CREATE INDEX IF NOT EXISTS worker_sessions_parent_idx
    ON prakta.worker_sessions(parent_kind, parent_id);
CREATE INDEX IF NOT EXISTS worker_sessions_thing_idx ON prakta.worker_sessions(thing_id);
CREATE INDEX IF NOT EXISTS worker_sessions_engine_idx
    ON prakta.worker_sessions(worker, engine_session_id)
    WHERE engine_session_id <> '';

CREATE TABLE IF NOT EXISTS prakta.worker_events (
    run_id      TEXT NOT NULL REFERENCES prakta.worker_sessions(run_id) ON DELETE CASCADE,
    seq         BIGINT NOT NULL,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    type        TEXT NOT NULL
                CHECK (type IN ('said', 'thought', 'tool', 'asked', 'usage', 'ended')),
    payload     JSONB NOT NULL,
    speaker     JSONB,
    PRIMARY KEY (run_id, seq)
);

CREATE INDEX IF NOT EXISTS worker_events_type_idx
    ON prakta.worker_events(run_id, type);

-- ----------------------------------------------------------------- things

CREATE TABLE IF NOT EXISTS prakta.things (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'running'
                    CHECK (status IN ('waiting', 'running', 'done')),
    root_cause      TEXT NOT NULL DEFAULT '',
    root_session_id TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    done_at         TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS things_status_idx ON prakta.things(status);

-- Membership edges: a thing is the closure over sessions reachable via
-- "started by"/"woken by" (Decision 22).
CREATE TABLE IF NOT EXISTS prakta.thing_sessions (
    thing_id    TEXT NOT NULL REFERENCES prakta.things(id) ON DELETE CASCADE,
    session_id  TEXT NOT NULL,
    session_kind TEXT NOT NULL CHECK (session_kind IN ('conversation', 'worker')),
    role        TEXT NOT NULL DEFAULT 'member'
                CHECK (role IN ('root', 'started', 'woken', 'handoff')),
    added_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (thing_id, session_id, session_kind)
);

CREATE INDEX IF NOT EXISTS thing_sessions_session_idx
    ON prakta.thing_sessions(session_id, session_kind);

-- Every agent turn's wake cause, written when Prakta delivers/sends
-- (Decision 22). noeta's deliver() cannot carry metadata.
CREATE TABLE IF NOT EXISTS prakta.turn_causes (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id      TEXT NOT NULL,
    task_id         TEXT NOT NULL DEFAULT '',
    turn_seq        BIGINT NOT NULL DEFAULT 0,
    cause_kind      TEXT NOT NULL
                    CHECK (cause_kind IN ('channel_message', 'owner', 'worker_session',
                                         'ask_answer', 'agent_message', 'schedule')),
    ref             TEXT NOT NULL DEFAULT '',
    root_id         TEXT NOT NULL DEFAULT '',
    thing_id        TEXT NOT NULL DEFAULT '',
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at    TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS turn_causes_session_idx
    ON prakta.turn_causes(session_id, id);
CREATE INDEX IF NOT EXISTS turn_causes_root_idx ON prakta.turn_causes(root_id);
CREATE INDEX IF NOT EXISTS turn_causes_thing_idx ON prakta.turn_causes(thing_id);
CREATE INDEX IF NOT EXISTS turn_causes_ref_idx
    ON prakta.turn_causes(cause_kind, ref);

-- ------------------------------------------------------------------ asks

CREATE TABLE IF NOT EXISTS prakta.asks (
    id                  TEXT PRIMARY KEY,
    session_id          TEXT NOT NULL,
    also_shown_in       JSONB NOT NULL DEFAULT '[]'::jsonb,
    kind                TEXT NOT NULL DEFAULT 'question'
                        CHECK (kind IN ('question', 'permission')),
    source              TEXT NOT NULL DEFAULT 'noeta'
                        CHECK (source IN ('noeta', 'worker', 'model_failure')),
    task_id             TEXT NOT NULL DEFAULT '',
    run_id              TEXT NOT NULL DEFAULT '',
    request_id          TEXT NOT NULL DEFAULT '',
    title               TEXT NOT NULL DEFAULT '',
    question            TEXT NOT NULL DEFAULT '',
    quote               TEXT NOT NULL DEFAULT '',
    facts               JSONB NOT NULL DEFAULT '[]'::jsonb,
    options             JSONB NOT NULL DEFAULT '[]'::jsonb,
    free_text_allowed   BOOLEAN NOT NULL DEFAULT TRUE,
    status              TEXT NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'answered', 'expired', 'superseded')),
    answer              TEXT NOT NULL DEFAULT '',
    picked_index        INTEGER,
    answered_at         TIMESTAMPTZ,
    answered_by         JSONB,
    answered_via        TEXT NOT NULL DEFAULT '',
    failure             JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at          TIMESTAMPTZ,
    UNIQUE (task_id, request_id)
);

CREATE INDEX IF NOT EXISTS asks_session_idx ON prakta.asks(session_id);
CREATE INDEX IF NOT EXISTS asks_status_idx ON prakta.asks(status) WHERE status = 'open';
CREATE INDEX IF NOT EXISTS asks_run_idx ON prakta.asks(run_id) WHERE run_id <> '';

-- Which notification channels have already been told about an ask (Decision 24).
CREATE TABLE IF NOT EXISTS prakta.asks_notified (
    ask_id      TEXT NOT NULL REFERENCES prakta.asks(id) ON DELETE CASCADE,
    channel     TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'ask',
    notified_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ask_id, channel)
);

-- -------------------------------------------------------------- routing

CREATE TABLE IF NOT EXISTS prakta.bindings (
    id              TEXT PRIMARY KEY,
    channel         TEXT NOT NULL,
    chat_id         TEXT NOT NULL DEFAULT '',
    match_type      TEXT NOT NULL DEFAULT 'group'
                    CHECK (match_type IN ('owner_dm', 'group', 'allowlist_dms',
                                         'owner_slash_ai', 'web')),
    match_label     TEXT NOT NULL DEFAULT '',
    agent_id        TEXT NOT NULL,
    wake_mode       TEXT NOT NULL DEFAULT 'at' CHECK (wake_mode IN ('at', 'all')),
    group_note      TEXT NOT NULL DEFAULT '',
    note_version    INTEGER NOT NULL DEFAULT 0,
    allowlist       JSONB NOT NULL DEFAULT '[]'::jsonb,
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (channel, chat_id, match_type)
);

CREATE INDEX IF NOT EXISTS bindings_channel_idx ON prakta.bindings(channel, enabled);
CREATE INDEX IF NOT EXISTS bindings_agent_idx ON prakta.bindings(agent_id);

-- ------------------------------------------------------------- schedules

CREATE TABLE IF NOT EXISTS prakta.schedules (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    title               TEXT NOT NULL DEFAULT '',
    agent_id            TEXT NOT NULL DEFAULT '',
    plugin_name         TEXT NOT NULL DEFAULT '',
    job_name            TEXT NOT NULL DEFAULT '',
    cron                TEXT NOT NULL,
    timezone            TEXT NOT NULL DEFAULT 'UTC',
    enabled             BOOLEAN NOT NULL DEFAULT TRUE,
    target_session_id   TEXT NOT NULL DEFAULT '',
    last_run_at         TIMESTAMPTZ,
    next_run_at         TIMESTAMPTZ,
    last_status         TEXT NOT NULL DEFAULT ''
                        CHECK (last_status IN ('', 'ok', 'error', 'running')),
    last_error          TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS schedules_due_idx
    ON prakta.schedules(enabled, next_run_at);
CREATE INDEX IF NOT EXISTS schedules_agent_idx ON prakta.schedules(agent_id);

-- --------------------------------------------------------------- models

CREATE TABLE IF NOT EXISTS prakta.providers (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    family          TEXT NOT NULL DEFAULT 'openai_compat'
                    CHECK (family IN ('anthropic', 'openai_compat',
                                      'openai_responses', 'scripted', 'other')),
    base_url        TEXT NOT NULL DEFAULT '',
    secret_key      TEXT NOT NULL DEFAULT '',
    settings        JSONB NOT NULL DEFAULT '{}'::jsonb,
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS prakta.models (
    id              TEXT PRIMARY KEY,
    provider_id     TEXT REFERENCES prakta.providers(id) ON DELETE SET NULL,
    name            TEXT NOT NULL DEFAULT '',
    family          TEXT NOT NULL DEFAULT '',
    context_window  INTEGER NOT NULL DEFAULT 0,
    supports_tools  BOOLEAN NOT NULL DEFAULT TRUE,
    supports_vision BOOLEAN NOT NULL DEFAULT FALSE,
    effort_levels   JSONB NOT NULL DEFAULT '[]'::jsonb,
    catalog         JSONB NOT NULL DEFAULT '{}'::jsonb,
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS models_provider_idx ON prakta.models(provider_id);

-- ---------------------------------------------------------------- usage

-- Raw per model call (worker Usage events + noeta usage), the source of the
-- daily rollups and thing/agent/model breakdowns.
CREATE TABLE IF NOT EXISTS prakta.usage_records (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at                  TIMESTAMPTZ NOT NULL DEFAULT now(),
    day                 DATE NOT NULL DEFAULT CURRENT_DATE,
    agent_id            TEXT NOT NULL DEFAULT '',
    worker              TEXT NOT NULL DEFAULT '',
    model               TEXT NOT NULL DEFAULT '',
    session_id          TEXT NOT NULL DEFAULT '',
    run_id              TEXT NOT NULL DEFAULT '',
    thing_id            TEXT NOT NULL DEFAULT '',
    input_tokens        BIGINT NOT NULL DEFAULT 0,
    output_tokens       BIGINT NOT NULL DEFAULT 0,
    cache_read_tokens  BIGINT NOT NULL DEFAULT 0,
    cache_write_tokens BIGINT NOT NULL DEFAULT 0,
    cost_usd            NUMERIC(14, 6) NOT NULL DEFAULT 0,
    cumulative          BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS usage_records_day_idx ON prakta.usage_records(day);
CREATE INDEX IF NOT EXISTS usage_records_session_idx ON prakta.usage_records(session_id);
CREATE INDEX IF NOT EXISTS usage_records_thing_idx ON prakta.usage_records(thing_id);
CREATE INDEX IF NOT EXISTS usage_records_model_idx ON prakta.usage_records(model);

CREATE TABLE IF NOT EXISTS prakta.usage_daily (
    day                 DATE NOT NULL,
    agent_id            TEXT NOT NULL DEFAULT '',
    worker              TEXT NOT NULL DEFAULT '',
    model               TEXT NOT NULL DEFAULT '',
    session_id          TEXT NOT NULL DEFAULT '',
    thing_id            TEXT NOT NULL DEFAULT '',
    calls               BIGINT NOT NULL DEFAULT 0,
    input_tokens        BIGINT NOT NULL DEFAULT 0,
    output_tokens       BIGINT NOT NULL DEFAULT 0,
    cache_read_tokens   BIGINT NOT NULL DEFAULT 0,
    cache_write_tokens  BIGINT NOT NULL DEFAULT 0,
    cost_usd            NUMERIC(14, 6) NOT NULL DEFAULT 0,
    PRIMARY KEY (day, agent_id, worker, model, session_id, thing_id)
);

-- -------------------------------------------------------------- plugins

CREATE TABLE IF NOT EXISTS prakta.plugin_installs (
    name            TEXT PRIMARY KEY,
    version         TEXT NOT NULL DEFAULT '',
    description     TEXT NOT NULL DEFAULT '',
    api             INTEGER NOT NULL DEFAULT 1,
    ui_api          INTEGER NOT NULL DEFAULT 0,
    brings          JSONB NOT NULL DEFAULT '{}'::jsonb,
    manifest        JSONB NOT NULL DEFAULT '{}'::jsonb,
    source          TEXT NOT NULL DEFAULT 'entrypoint'
                    CHECK (source IN ('entrypoint', 'local', 'market', 'git')),
    source_url      TEXT NOT NULL DEFAULT '',
    source_commit   TEXT NOT NULL DEFAULT '',
    market_id       TEXT NOT NULL DEFAULT '',
    install_path    TEXT NOT NULL DEFAULT '',
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    bundled         BOOLEAN NOT NULL DEFAULT FALSE,
    error           TEXT NOT NULL DEFAULT '',
    installed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS prakta.plugin_settings (
    plugin_name     TEXT NOT NULL
                    REFERENCES prakta.plugin_installs(name) ON DELETE CASCADE,
    key             TEXT NOT NULL,
    value           JSONB NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (plugin_name, key)
);

CREATE TABLE IF NOT EXISTS prakta.markets (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    url             TEXT NOT NULL DEFAULT '',
    branch          TEXT NOT NULL DEFAULT 'main',
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    entries         JSONB NOT NULL DEFAULT '[]'::jsonb,
    last_synced_at  TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------- settings

CREATE TABLE IF NOT EXISTS prakta.settings (
    key         TEXT PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------- housekeeping

CREATE OR REPLACE FUNCTION prakta.set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'machines', 'projects', 'branches', 'pull_requests', 'persons',
        'conversations', 'worker_sessions', 'things', 'bindings',
        'schedules', 'providers', 'models', 'plugin_installs', 'markets'
    ] LOOP
        EXECUTE format(
            'DROP TRIGGER IF EXISTS %1$s_set_updated_at ON prakta.%1$s;
             CREATE TRIGGER %1$s_set_updated_at BEFORE UPDATE ON prakta.%1$s
             FOR EACH ROW EXECUTE FUNCTION prakta.set_updated_at()', t);
    END LOOP;
END $$;
