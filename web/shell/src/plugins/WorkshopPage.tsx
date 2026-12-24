import { useMemo, useState } from "react";
import { usePlugins } from "../api/queries";
import { useOpenTask } from "../api/tasks";
import { Composer } from "../conversation/Composer";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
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
  description: "看服务是否正常，挂了叫 Bot 去查",
  settings: [
    { key: "urls", title: "盯哪些地址", type: "list", required: true },
    { key: "project", title: "代码在哪个项目", type: "project" },
  ],
  actions: [{ name: "restart", title: "重启服务", ask: true }],
  events: [{ name: "down", title: "服务挂了" }],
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
    <Page scroll={false}>
      <div className="shop">
        <div className="left">
          <Hero title="做一个插件" />
          <Composer
            draft="plugin"
            label="说说要接什么，Bot 替你写"
            autoFocus
            onSend={async (said) => {
              if (problem) throw new Error(`清单还没写对：${problem}。改好再发，或者清空它`);
              const sketch = text !== START_TEXT && text.trim() ? `\n\n照这份清单做：\n\n\`\`\`json\n${text.trim()}\n\`\`\`` : "";
              const task = await openTask({ prompt: `做一个插件：${said}${sketch}` });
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
          <Section title="清单" about="想自己定就改，改过的会一起交给 Bot；不改就由它来写" />
          <textarea className="code" spellCheck={false} aria-label="插件清单" value={text} onChange={(e) => edit(e.target.value)} />
          <p className="bad" role="status">
            {problem}
          </p>
        </div>
        <div className="right">
          <div className="rh">
            <span className="hint">做好以后它的页面是这样</span>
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
              <ErrorBoundary of={drawn} instead={<p className="none">这份清单画不出来</p>}>
                <PluginBody manifest={drawn} />
              </ErrorBoundary>
            </div>
          </div>
        </div>
      </div>
    </Page>
  );
}
