-- 0110_workspace_titles: the owner-facing name of a branch workspace. The git
-- branch name never changes after creation; this title is edited freely and
-- goes away with the branch row (a same-name recreation starts untitled).
CREATE TABLE IF NOT EXISTS prakta.workspace_titles (
    branch_id   TEXT PRIMARY KEY REFERENCES prakta.branches(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
