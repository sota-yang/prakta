import { useState } from "react";
import { useMachines, useModels, usePlugins, useWorkers } from "../api/queries";
import { useRefreshModels, useSetContextWindow, useSetDefaultModel, useSetUsualModel } from "../api/settings";
import type { ModelChoice, ModelSourceState, Plugin } from "../api/types";
import { fromHere, go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { ModelPick } from "../models/ModelPick";
import { EngineModel } from "../plugins/EngineRows";
import { stateOf } from "../plugins/state";
import { Button, IconButton, Pick, SearchBox, Switch } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import { lengthText, tokensOf } from "./tokensText";
import { useGeneral } from "./useGeneral";

/** Shown at first; the others are found by searching. */
const LISTED = 12;

const bringsModels = (p: Plugin) => !!p.brings?.includes("models");

/** Which models there are, which are used when nobody says, and which stand first in every list. */
export function ModelsPart() {
  const shell = useShell();
  const config = useModels().data;
  const plugins = usePlugins().data?.items ?? [];
  const setDefault = useSetDefaultModel().mutateAsync;
  const refresh = useRefreshModels();
  const engines = (useWorkers().data?.items ?? []).filter((w) => w.enabled !== false && w.models.length);
  const more = plugins.filter((p) => bringsModels(p) && stateOf(p) === "off");
  if (!config) return null;
  const none = !config.sources.length;

  const addSource = (at: HTMLElement) =>
    shell.menu(at, [
      ...more.map((p) => ({
        label: p.name,
        detail: p.desc,
        icon: <PluginMark icon={p.icon} id={p.id} />,
        run: () => go(fromHere(path("plugins", p.id))),
      })),
      { label: "创建插件", run: () => go("plugins/new") },
    ]);

  return (
    <>
      <Card>
        <Row title="默认模型">
          <ModelPick
            value={{}}
            onChange={(v) =>
              void setDefault({ ...(v.model ? { model: v.model } : {}), ...(v.effort ? { effort: v.effort } : {}) }).catch((error: unknown) =>
                shell.failed(error, "切换失败，请重试"),
              )
            }
          />
        </Row>
      </Card>
      {engines.length ? (
        <>
          <Section title="编码 Agent" />
          <Card>
            {engines.length > 1 ? <DefaultEngine /> : null}
            {engines.map((w) => (
              <EngineModel key={w.id} worker={w} named />
            ))}
          </Card>
        </>
      ) : null}
      {config.sources.map((source) => (
        <SourceModels key={source.id} source={source} models={config.models.filter((m) => m.source === source.id)} first={config.default_model} assumed={config.assumed_context_window} />
      ))}
      {none ? (
        <>
          <Section title="模型服务" />
          <Card empty="暂无模型服务" />
        </>
      ) : null}
      <div className="acts mt">
        <Button icon="plus" aria-haspopup="menu" onClick={(e) => addSource(e.currentTarget)}>
          添加模型服务
        </Button>
        {none ? null : (
          <Button
            kind="quiet"
            busy={refresh.isPending}
            onClick={() =>
              refresh.mutate(undefined, {
                onSuccess: (now) => shell.toast(`共 ${now.models.length} 个模型`),
                onError: (error) => shell.failed(error, "刷新失败，请重试"),
              })
            }
          >
            刷新模型列表
          </Button>
        )}
      </div>
    </>
  );
}

/** Who writes code when a Bot does not name an engine. */
function DefaultEngine() {
  const shell = useShell();
  const { general, change } = useGeneral();
  const engines = (useWorkers().data?.items ?? []).filter((w) => w.enabled !== false);
  const installs = useMachines().data?.items.flatMap((m) => m.workers ?? []) ?? [];
  // The same choice the `prakta` command makes for a Bot when nothing was chosen here.
  const usable = (id: string) => installs.some((i) => i.worker_id === id && i.state === "installed" && i.logged_in !== false);
  const now = engines.find((w) => w.id === general?.default_coder) ?? engines.find((w) => usable(w.id)) ?? engines[0];
  return (
    <Row title="默认编码 Agent">
      <Pick
        label={`默认编码 Agent：${now?.name ?? ""}`}
        onOpen={(at) =>
          shell.menu(
            at,
            engines.map((w) => ({
              label: w.name,
              icon: <PluginMark icon={w.icon} id={w.id} />,
              on: w.id === now?.id,
              run: () => void change({ default_coder: w.id }),
            })),
          )
        }
      >
        {now ? <PluginMark icon={now.icon} id={now.id} /> : null}
        <span className="el">{now?.name}</span>
      </Pick>
    </Row>
  );
}

/** How long a conversation with a model gets before what is older is summarized; the owner's to say where nobody else does. */
function ContextLength({ model, assumed }: { model: ModelChoice; assumed: number }) {
  const shell = useShell();
  const save = useSetContextWindow().mutateAsync;
  const { context_window: known, context_window_from: from } = model;
  const text = known ? `上下文 ${lengthText(known)}` : "设置上下文";
  if (from === "list") return <span className="v num">{text}</span>;
  return (
    <Button
      kind="quiet"
      aria-label={`${model.title}：${text}`}
      onClick={() =>
        void shell.ask({
          title: "上下文长度",
          note: `${model.title} 支持的 token 数。对话接近这个长度时，较早的内容会被压缩；填得比实际大会导致调用失败。`,
          fields: [{ key: "tokens", title: "长度", type: "string", placeholder: "例如 256K、1M", description: `留空则用模型服务给出的长度，没有时按 ${lengthText(assumed)}计算` }],
          values: { tokens: from === "owner" ? String(known) : "" },
          confirm: "保存",
          submit: async ({ tokens }) => save({ model: model.id, tokens: tokensOf(String(tokens ?? "")) }),
          failed: "保存失败，请重试",
        })
      }
    >
      {text}
    </Button>
  );
}

function SourceModels({ source, models, first, assumed }: { source: ModelSourceState; models: ModelChoice[]; first: string; assumed: number }) {
  const shell = useShell();
  const [q, setQ] = useState("");
  // The order they stood in when this was opened: a row does not jump away under the switch.
  const [opened] = useState(() => new Set(models.filter((m) => m.usual).map((m) => m.id)));
  const setUsual = useSetUsualModel().mutateAsync;
  const words = q.trim().toLowerCase();
  const sorted = [...models].sort((a, b) => Number(opened.has(b.id)) - Number(opened.has(a.id)));
  const found = words ? sorted.filter((m) => `${m.title} ${m.id}`.toLowerCase().includes(words)) : sorted;
  const shown = words ? found : found.slice(0, Math.max(LISTED, opened.size));
  return (
    <>
      <Section
        title={
          <span className="inl">
            <PluginMark icon={source.icon} id={source.plugin_id ?? source.id} size="l" />
            {source.title}
          </span>
        }
        about={source.error ? undefined : `${source.model_count} 个模型，开启的在选择列表中置顶`}
        right={
          <>
            {models.length > LISTED ? <SearchBox label="搜索模型" value={q} onChange={setQ} /> : null}
            {source.plugin_id ? (
              <IconButton icon="sliders" label={`${source.title} 的设置`} onClick={() => go(fromHere(path("plugins", source.plugin_id!)))} />
            ) : null}
          </>
        }
      />
      {source.error ? <p className="none bad">读取失败：{source.error}</p> : null}
      {source.error && !models.length ? null : (
        <Card className="mlist" empty={words ? "无匹配结果" : "暂无模型"}>
          {shown.map((m) => (
            <Row key={m.id} title={<span className="mono">{m.title}</span>}>
              {m.id === first ? <span className="v">默认</span> : null}
              <ContextLength model={m} assumed={assumed} />
              <Switch
                label={`常用 ${m.title}`}
                on={m.usual}
                onChange={(usual) => void setUsual({ model: m.id, usual }).catch((error: unknown) => shell.failed(error, "保存失败，请重试"))}
              />
            </Row>
          ))}
          {found.length > shown.length ? <p className="none pad">另有 {found.length - shown.length} 个，可通过搜索查找</p> : null}
        </Card>
      )}
    </>
  );
}
