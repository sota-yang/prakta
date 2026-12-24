import { encode } from "uqr";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useCancelSignIn, useCheckAccount, useFollowSignIn, usePluginAccounts, useSignIn } from "../api/plugins";
import { cjkSpace, type Plugin, type PluginAccount } from "../api/types";
import { useShell } from "../frame/shell";
import { Button } from "../ui/controls";
import { Card, Row, Section } from "../ui/rows";
import { clock } from "../ui/when";
import type { Manifest } from "./manifest";
import { useTrust } from "./useConnect";

type Declared = NonNullable<Manifest["accounts"]>[number];

/** Who a plugin works as. Signing in is a page of the service that the owner confirms. */
export function Accounts({ declared, plugin }: { declared: Declared[]; plugin: Plugin }) {
  const accounts = usePluginAccounts(plugin.id);
  return (
    <Section title="账号">
      <Card>
        {declared.map((a) => {
          const account = accounts.data?.items.find((x) => x.name === a.name);
          if (account) return <AccountRow key={a.name} plugin={plugin} account={account} />;
          return (
            <Row key={a.name} title={a.title} about={a.description}>
              {accounts.isFetching ? <span className="v">正在检查</span> : null}
              {accounts.isError && !accounts.isFetching ? (
                <>
                  <span className="v bad">检查失败</span>
                  <Button onClick={() => void accounts.refetch()}>重新检查</Button>
                </>
              ) : null}
            </Row>
          );
        })}
      </Card>
    </Section>
  );
}

function AccountRow({ plugin, account }: { plugin: Plugin; account: PluginAccount }) {
  const shell = useShell();
  const trust = useTrust();
  const signIn = useSignIn(plugin.id);
  const cancel = useCancelSignIn(plugin.id);
  const check = useCheckAccount(plugin.id);
  const { sign_in: last, ok, incomplete, text } = account;
  useFollowSignIn(plugin.id, account, (now) => {
    if (now.sign_in?.state === "done") shell.toast(cjkSpace(`已连接${now.title}`));
    // It is signed in, and something else keeps the plugin from working.
    else if (now.ok && !now.incomplete) shell.toast(cjkSpace(`已登录${now.title}。${now.sign_in?.text ?? ""}`));
  });
  const start = async () => {
    if (!(await trust(plugin))) return;
    await signIn.mutateAsync(account.name).catch((error: unknown) => shell.failed(error, "未能开始登录，请重试"));
  };
  const link = last?.state === "waiting" ? last : null;
  const starting = last?.state === "starting";
  const works = ok && !incomplete;
  // Why signing in failed goes before what the account itself lacks.
  const problem = link || works ? "" : (last?.state === "failed" && last.text) || text;
  return (
    <>
      <Row
        title={account.title}
        about={
          <>
            {account.description}
            {problem ? <span className="bad">{problem}</span> : null}
          </>
        }
      >
        {ok && !link && !starting ? <span className="v ok">{account.account || "已连接"}</span> : null}
        {link || starting ? (
          <>
            <span className="v">{link ? "等待确认" : "正在获取链接"}</span>
            <Button busy={cancel.isPending} onClick={() => void cancel.mutateAsync(account.name).catch((error: unknown) => shell.failed(error))}>
              取消
            </Button>
          </>
        ) : null}
        {text && !works && !link && !starting ? (
          <Button busy={check.isPending} onClick={() => void check.mutateAsync(account.name).catch((error: unknown) => shell.failed(error))}>
            重新检查
          </Button>
        ) : null}
        {!works && !link && !starting ? (
          <Button kind={ok ? "plain" : "pri"} busy={signIn.isPending} onClick={() => void start()}>
            {incomplete ? "补充授权" : text ? "重新登录" : account.action}
          </Button>
        ) : null}
      </Row>
      {link?.url ? <Confirm url={link.url} text={link.text} until={link.expires_at} asked={signIn.isSuccess} /> : null}
    </>
  );
}

/** The page to confirm on: here, or on the phone that is signed in there already. */
function Confirm({ url, text, until, asked }: { url: string; text: string; until: number | null; asked: boolean }) {
  const shell = useShell();
  const about = useId();
  const go = useRef<HTMLAnchorElement>(null);
  const [byHand, setByHand] = useState(false);
  // The button that was pressed is gone.
  useEffect(() => {
    if (asked) go.current?.focus();
  }, [asked]);
  const copy = () => {
    // No clipboard outside a secure context (plain http on another host).
    void (navigator.clipboard?.writeText(url) ?? Promise.reject(new Error("no clipboard"))).then(
      () => shell.toast("已复制链接"),
      () => setByHand(true),
    );
  };
  return (
    <div className="signin">
      <QrCode text={url} />
      <div className="x">
        <p id={about} aria-live="polite">
          {text}
        </p>
        <small>
          用手机扫码，或在浏览器中打开。{until ? cjkSpace(`${clock(new Date(until * 1000).toISOString())} 前有效。`) : null}
        </small>
        <div className="acts">
          <a ref={go} className="btn pri sm" href={url} target="_blank" rel="noreferrer" aria-describedby={about}>
            前往确认
          </a>
          {byHand ? null : <Button onClick={copy}>复制链接</Button>}
        </div>
        {byHand ? <input className="in full" readOnly autoFocus aria-label="链接，请手动复制" value={url} onFocus={(e) => e.currentTarget.select()} /> : null}
      </div>
    </div>
  );
}

function QrCode({ text }: { text: string }) {
  const { size, path } = useMemo(() => {
    const { size, data } = encode(text, { border: 2 });
    return { size, path: data.flatMap((row, y) => row.flatMap((dark, x) => (dark ? [`M${x} ${y}h1v1h-1z`] : []))).join("") };
  }, [text]);
  return (
    <svg className="qr" viewBox={`0 0 ${size} ${size}`} shapeRendering="crispEdges" role="img" aria-label="登录二维码">
      <path d={path} />
    </svg>
  );
}
