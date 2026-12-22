import { useState, type FormEvent, useEffect } from "react";
import { useLogin, useSession } from "../api/queries";
import { LogoMark } from "../components/Avatar";
import { Button } from "../components/controls";
import { useShell } from "../app/shellContext";
import { workspaceDiffKey, workspaceFileKey } from "../app/router";

// A deleted incarnation's branch name may now belong to a new workspace.
const GONE_TEXT = "此对话的工作区已删除，文件和改动不再可用";

/**
 * Legacy session-scoped `file:<sid>:<path>` links resolve to the canonical
 * workspace key `wf:<project>:<branch>:<path>` so the same file in a shared
 * worktree is one tab no matter which session opened it.
 */
export function LegacyFileRedirect({ sessionId, path }: { sessionId: string; path: string }) {
  const shell = useShell();
  const { data: session } = useSession(sessionId);
  useEffect(() => {
    const project = session?.place.project_id;
    const branch = session?.place.branch;
    if (!project || !branch || session.workspace_gone) return;
    const next = workspaceFileKey(project, branch, path);
    shell.go(next);
    shell.closeTab(`file:${sessionId}:${path}`);
  }, [session, shell, sessionId, path]);
  return (
    <div className="body" data-sk={`file:${sessionId}:${path}`}>
      {session?.workspace_gone ? <div className="empty">{GONE_TEXT}</div> : null}
    </div>
  );
}

/** Legacy `diff:<sid>[/<path>]` links resolve to `wd:<project>:<branch>[/<path>]`. */
export function LegacyDiffRedirect({ sessionId, path }: { sessionId: string; path?: string }) {
  const shell = useShell();
  const { data: session } = useSession(sessionId);
  useEffect(() => {
    const project = session?.place.project_id;
    const branch = session?.place.branch;
    if (!project || !branch || session.workspace_gone) return;
    const next = workspaceDiffKey(project, branch, path);
    shell.go(next);
    shell.closeTab(path ? `diff:${sessionId}:${path}` : `diff:${sessionId}`);
  }, [session, shell, sessionId, path]);
  return (
    <div className="body" data-sk={`diff:${sessionId}`}>
      {session?.workspace_gone ? <div className="empty">{GONE_TEXT}</div> : null}
    </div>
  );
}

/** Placeholder for routes the next builder fills in (doc, skill, plugins, settings, usage). */
export function PendingView({ title }: { title: string }) {
  return (
    <div className="body">
      <div className="empty">{title}：这一页还在做。</div>
    </div>
  );
}

/** Owner-token login (Decision 11): trades the token for the session cookie. */
export function LoginView({ theme }: { theme: "light" | "dark" }) {
  const login = useLogin();
  const [token, setToken] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (token.trim()) login.mutate(token.trim());
  };
  return (
    <div className="app login" data-theme={theme} id="app">
      <main className="work">
        <div className="body">
          <form className="newv loginf" onSubmit={submit}>
            <LogoMark className="mark login-mark" />
            <h1>登录 Prakta</h1>
            <label className="login-label" htmlFor="login-token">
              主人令牌
            </label>
            <input
              id="login-token"
              className="login-token pinput mono"
              type="password"
              autoFocus
              autoComplete="current-password"
              aria-invalid={login.isError || undefined}
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
            <p className="login-hint">
              在主机器的 <span className="mono">~/.prakta/secrets.json</span> 里
            </p>
            {login.isError ? (
              <p className="errt" role="alert">
                令牌不对
              </p>
            ) : null}
            <Button type="submit" variant="pri" className="login-go" disabled={!token.trim() || login.isPending}>
              {login.isPending ? "登录中…" : "登录"}
            </Button>
          </form>
        </div>
      </main>
    </div>
  );
}
