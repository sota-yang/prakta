import { useState } from "react";
import { ApiError } from "../api/client";
import { useLogin } from "../api/queries";
import { Button } from "../ui/controls";
import { Logo } from "../ui/marks";
import { savedTheme, useThemeOnPage } from "./ShellProvider";

/** Trades the owner's token for the session cookie. */
export function Login() {
  const login = useLogin();
  const [token, setToken] = useState("");
  useThemeOnPage(savedTheme());
  return (
    <div id="app" className="noside">
      <main id="main">
        <div className="scroll">
          <form
            className="page center first"
            onSubmit={(e) => {
              e.preventDefault();
              if (token.trim()) login.mutate(token.trim());
            }}
          >
            <Logo size="xl" />
            <h1>登录 Prakta</h1>
            <input
              className="in full"
              type="password"
              autoFocus
              autoComplete="current-password"
              placeholder="主人令牌"
              aria-label="主人令牌"
              aria-invalid={login.isError || undefined}
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
            <p className="hint">
              {login.isError ? (
                <span className="bad" role="alert">
                  {login.error instanceof ApiError && login.error.status === 401 ? "令牌不对。" : "没能登录，Prakta 可能没在运行，请重试。"}
                </span>
              ) : null}
              在主机器的 <span className="mono">~/.prakta/secrets.json</span> 里
            </p>
            <div className="acts c mt">
              <Button kind="pri" size="lg" submit busy={login.isPending} disabled={!token.trim()}>
                登录
              </Button>
            </div>
          </form>
        </div>
      </main>
    </div>
  );
}
