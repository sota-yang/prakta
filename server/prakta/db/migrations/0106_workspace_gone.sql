-- 0106_workspace_gone: a worker row keeps its display name and cwd after its
-- named worktree is detached, but must never resolve through that name again.
ALTER TABLE prakta.worker_sessions
    ADD COLUMN IF NOT EXISTS workspace_gone_at TIMESTAMPTZ;

-- Rows already pointing at a missing branch are unambiguously detached.
UPDATE prakta.worker_sessions AS ws
SET branch_id = NULL,
    workspace_gone_at = now()
WHERE ws.workspace_gone_at IS NULL
  AND ws.branch_id IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM prakta.branches b WHERE b.id = ws.branch_id
  );

-- Older deletion listeners cleared branch_id. Recover only rows whose cwd is
-- recognisably a Prakta-managed worktree and that are not the live directory
-- of the branch row with the same name. In-place owner-checkout runs have the
-- project path (or a current branch worktree path) and stay unmarked.
UPDATE prakta.worker_sessions AS ws
SET workspace_gone_at = now()
WHERE ws.workspace_gone_at IS NULL
  AND ws.branch_id IS NULL
  AND POSITION('/.prakta/worktrees/' IN ws.cwd) > 0
  AND NOT EXISTS (
      SELECT 1 FROM prakta.projects p
      WHERE p.id = ws.project_id AND p.path = ws.cwd
  )
  AND NOT EXISTS (
      SELECT 1 FROM prakta.branches b
      WHERE b.project_id = ws.project_id
        AND b.name = ws.branch
        AND b.worktree_path = ws.cwd
  );
