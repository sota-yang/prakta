import { encode } from "uqr";
import { useMemo } from "react";
import { useFollowSignIn, usePluginAccounts, useSignIn } from "../api/plugins";
import { cjkSpace, type PluginAccount } from "../api/types";
import { useShell } from "../frame/shell";
import { Button } from "../ui/controls";
import { Card, Row, Section } from "../ui/rows";
import { clock } from "../ui/when";
import type { Manifest } from "./manifest";

type Declared = NonNullable<Manifest["accounts"]>[number];

/** Who a plugin works as. Signing in is a page of the service that the owner confirms. */
export function Accounts({ declared, pluginId }: { declared: Declared[]; pluginId: string }) {
  const accounts = usePluginAccounts(pluginId);
  return (
    <Section title="账号">
      <Card>
        {declared.map((a) => (
          <AccountRow key={a.name} pluginId={pluginId} declared={a} asking={accounts.isPending} account={accounts.data?.items.find((x) => x.name === a.name)} />
        ))}
      </Card>
    </Section>
  );
}

function AccountRow({ pluginId, declared, asking, account }: { pluginId: string; declared: Declared; asking: boolean; account?: PluginAccount }) {
  const shell = useShell();
  const signIn = useSignIn(pluginId);
  const link = account?.sign_in?.state === "waiting" ? account.sign_in : null;
  useFollowSignIn(pluginId, account, (now) => {
    if (now.ok) shell.toast(cjkSpace(`已连接${now.title}`));
  });
  const start = () => signIn.mutateAsync(declared.name).catch((error: unknown) => shell.failed(error, "未能开始登录，请重试"));
  // A sign-in that failed says why; then the account itself, when something is in its way.
  const problem = link || !account || (account.ok && !account.incomplete) ? "" : (account.sign_in?.state === "failed" && account.sign_in.text) || account.text;
  const name = account?.ok ? account.account || "已连接" : "";
  return (
    <>
      <Row
        title={declared.title}
        about={
          <>
            {declared.description}
            {problem ? <span className="bad">{problem}</span> : null}
          </>
        }
      >
        {name ? <span className="v ok">{name}</span> : null}
        {asking ? <span className="v">正在检查</span> : null}
        {link ? <span className="v">等待确认</span> : null}
        {account && !link && !(account.ok && !account.incomplete) ? (
          <Button kind={account.ok ? "plain" : "pri"} busy={signIn.isPending || account.sign_in?.state === "starting"} onClick={() => void start()}>
            {account.incomplete ? "补充授权" : account.text ? "重试" : account.action}
          </Button>
        ) : null}
      </Row>
      {link?.url ? <Confirm url={link.url} text={link.text} until={link.expires_at} /> : null}
    </>
  );
}

/** The page to confirm on: here, or on the phone that is signed in there already. */
function Confirm({ url, text, until }: { url: string; text: string; until: number | null }) {
  const shell = useShell();
  const copy = () => {
    // No clipboard outside a secure context (plain http on another host).
    void (navigator.clipboard?.writeText(url) ?? Promise.reject(new Error("no clipboard"))).then(
      () => shell.toast("已复制链接"),
      () => shell.toast("复制失败，请在按钮上右键复制链接"),
    );
  };
  return (
    <div className="signin" role="status">
      <QrCode text={url} />
      <div className="x">
        <p>{text}</p>
        <small>
          用手机扫码，或在浏览器中打开。{until ? cjkSpace(`${clock(new Date(until * 1000).toISOString())} 前有效。`) : null}
        </small>
        <div className="acts">
          <a className="btn pri sm" href={url} target="_blank" rel="noreferrer">
            前往确认
          </a>
          <Button onClick={copy}>复制链接</Button>
        </div>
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
