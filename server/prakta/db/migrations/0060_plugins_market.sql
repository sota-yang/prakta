-- 0060_plugins_market: market sync state and install subdirectories, owned by
-- the plugins block (Decision 29).

-- The marketplace repo commit the cached entries were read at, and why the
-- last sync failed ('' when it worked).
ALTER TABLE prakta.markets ADD COLUMN IF NOT EXISTS head_commit TEXT NOT NULL DEFAULT '';
ALTER TABLE prakta.markets ADD COLUMN IF NOT EXISTS error TEXT NOT NULL DEFAULT '';

-- Where in the fetched repo an installed plugin's directory is ('' = its root).
ALTER TABLE prakta.plugin_installs
    ADD COLUMN IF NOT EXISTS source_subdir TEXT NOT NULL DEFAULT '';
