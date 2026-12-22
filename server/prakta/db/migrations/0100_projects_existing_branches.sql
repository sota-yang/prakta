-- 0100_projects_existing_branches: a git branch that existed before Prakta
-- took it on is the owner's. Prakta removes the worktree it made for it, never
-- the branch itself.

ALTER TABLE prakta.branches ADD COLUMN IF NOT EXISTS branch_existed BOOLEAN NOT NULL DEFAULT FALSE;
