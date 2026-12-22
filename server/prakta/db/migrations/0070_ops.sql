-- 0070_ops: machine operations state, owned by the ops block.
-- Keys: backup_dir, self_upgrade_enabled, rollback_verified.

CREATE TABLE IF NOT EXISTS prakta.ops_state (
    key         TEXT PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
