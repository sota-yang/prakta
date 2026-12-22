-- 0080_api_settings: preferences the web shell sets, owned by the api block.
-- Keys: theme, default_coder, fallback_agent.

CREATE TABLE IF NOT EXISTS prakta.api_settings (
    key         TEXT PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
