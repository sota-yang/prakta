-- Branch facts the projects block refreshes from git (sync_branch_facts):
-- commits ahead/behind the base and line counts of the diff against it.
ALTER TABLE prakta.branches ADD COLUMN IF NOT EXISTS ahead INTEGER;
ALTER TABLE prakta.branches ADD COLUMN IF NOT EXISTS behind INTEGER;
ALTER TABLE prakta.branches ADD COLUMN IF NOT EXISTS added INTEGER;
ALTER TABLE prakta.branches ADD COLUMN IF NOT EXISTS removed INTEGER;
