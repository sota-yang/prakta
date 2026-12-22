-- 0052_models_default: the default model flag, owned by the models block.
-- At most one model is the default; with none, the first enabled model is.

ALTER TABLE prakta.models ADD COLUMN IF NOT EXISTS is_default BOOLEAN NOT NULL DEFAULT FALSE;

CREATE UNIQUE INDEX IF NOT EXISTS models_one_default_idx
    ON prakta.models ((TRUE)) WHERE is_default;
