import { useMemo, useState } from "react";
import { usePlugins } from "../api/queries";
import { useOpenTask } from "../api/tasks";
import { Composer } from "../conversation/Composer";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
import { WayBack } from "../frame/WayBack";
import { ErrorBoundary } from "../ui/ErrorBoundary";
import { PluginMark } from "../ui/marks";
import { Hero, Section } from "../ui/rows";
import { readManifest, type Manifest } from "./manifest";
import { PluginBody } from "./PluginBody";
import { isOwn } from "./state";

const START: Manifest & Record<string, unknown> = {
  name: "uptime",
  title: "服务监控",
  icon: "bars",
  description: "检查服务状态，异常时由 Bot 排查",
  settings: [
    { key: "urls", title: "监控地址", type: "list", required: true },
    { key: "project", title: "关联项目", type: "project" },
  ],
  actions: [{ name: "restart", title: "重启服务", ask: true }],
  events: [{ name: "down", title: "服务异常" }],
  views: [{ name: "status", title: "服务状态", places: ["home", "page"] }],
};
const START_TEXT = JSON.stringify(START, null, 2);

/**
 * Says what to connect; a Bot writes the plugin. The manifest beside it is a
 * sketch of what it will have, and goes along with the message once changed.
 */
export function WorkshopPage() {
  const openTask = useOpenTask().mutateAsync;
  const own = usePlugins().data?.items.filter(isOwn) ?? [];
  const [text, setText] = useState(START_TEXT);
  const [drawn, setDrawn] = useState<Manifest>(START);
  const read = useMemo(() => (text.trim() ? readManifest(text) : { manifest: START }), [text]);
  const edit = (next: string) => {
    setText(next);
    const now = next.trim() ? readManifest(next) : { manifest: START };
    if ("manifest" in now) setDrawn(now.manifest);
  };
  const problem = "problem" in read ? read.problem : "";
  return (
    <Page head={<WayBack to="plugins" label="插件" />} scroll={false}>
      <div className="shop">
        <div className="left">
          <Hero title="创建插件" />
          <Composer
            draft="plugin"
            label="描述要接入的服务或功能"
            autoFocus
            onSend={async (said) => {
              if (problem) throw new Error(`插件清单有误：${problem}`);
              const sketch = text !== START_TEXT && text.trim() ? `\n\n按以下插件清单实现：\n\n\`\`\`json\n${text.trim()}\n\`\`\`` : "";
              const task = await openTask({ prompt: `创建插件：${said}${sketch}` });
              go(path("t", task.id));
            }}
          />
          {own.length ? (
            <div className="tries v">
              {own.map((p) => (
                <button key={p.id} type="button" onClick={() => go(path("plugins", p.id))}>
                  <PluginMark icon={p.icon} id={p.id} />
                  {p.name}
                </button>
              ))}
            </div>
          ) : null}
          <Section title="插件清单" about="可选，修改后随需求一起提交" />
          <textarea className="code" spellCheck={false} aria-label="插件清单" value={text} onChange={(e) => edit(e.target.value)} />
          <p className="bad" role="status">
            {problem}
          </p>
        </div>
        <div className="right">
          <div className="rh">
            <span className="hint">页面预览</span>
          </div>
          <div className="rb">
            <div className="page prev">
              <div className="hero">
                <PluginMark icon={drawn.icon} id={drawn.name} size="xl" />
                <div className="x">
                  <h1>{drawn.title || drawn.name}</h1>
                  <span className="hint">{drawn.description}</span>
                </div>
              </div>
              <ErrorBoundary of={drawn} instead={<p className="none">无法预览</p>}>
                <PluginBody manifest={drawn} />
              </ErrorBoundary>
            </div>
          </div>
        </div>
      </div>
    </Page>
  );
}
