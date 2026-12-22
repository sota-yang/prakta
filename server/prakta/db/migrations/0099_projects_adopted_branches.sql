-- 0099_projects_adopted_branches: a branch Prakta took on in the linked git
-- worktree it was already checked out in is adopted. Merging or deleting it
-- forgets the row and leaves that worktree and the git branch where they are.

ALTER TABLE prakta.branches ADD COLUMN IF NOT EXISTS adopted BOOLEAN NOT NULL DEFAULT FALSE;
