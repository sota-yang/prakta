import { useState } from "react";
import { useMachines, useModels, usePlugins, useWorkers } from "../api/queries";
import { useRefreshModels, useSetDefaultModel, useSetUsualModel } from "../api/settings";
import type { ModelChoice, ModelSourceState, Plugin } from "../api/types";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { ModelPick } from "../models/ModelPick";
import { EngineModel } from "../plugins/EngineRows";
import { stateOf } from "../plugins/state";
import { Button, IconButton, Pick, SearchBox, Switch } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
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
        run: () => go(path("plugins", p.id)),
      })),
      { label: "别的来源", detail: "让 Bot 做一个插件接上它", run: () => go("plugins/new") },
    ]);

  return (
    <>
      <Card>
        <Row title="Bot 默认用" about="没给 Bot 单独选模型时用它">
          <ModelPick
            value={{}}
            onChange={(v) =>
              void setDefault({ ...(v.model ? { model: v.model } : {}), ...(v.effort ? { effort: v.effort } : {}) }).catch((error: unknown) =>
                shell.failed(error, "没换成，请重试"),
              )
            }
          />
        </Row>
      </Card>
      {engines.length ? (
        <>
          <Section title="写代码时" about="它们用自己的模型" />
          <Card>
            {engines.length > 1 ? <DefaultEngine /> : null}
            {engines.map((w) => (
              <EngineModel key={w.id} worker={w} named />
            ))}
          </Card>
        </>
      ) : null}
      {config.sources.map((source) => (
        <SourceModels key={source.id} source={source} models={config.models.filter((m) => m.source === source.id)} first={config.default_model} />
      ))}
      {none ? (
        <>
          <Section title="来源" />
          <Card empty="还没接模型。接上一个来源，它有的模型会自动列在这里。" />
        </>
      ) : null}
      <div className="acts mt">
        <Button icon="plus" aria-haspopup="menu" onClick={(e) => addSource(e.currentTarget)}>
          {none ? "接一个来源" : "再接一个来源"}
        </Button>
        {none ? null : (
          <Button
            kind="quiet"
            busy={refresh.isPending}
            onClick={() =>
              refresh.mutate(undefined, {
                onSuccess: (now) => shell.toast(`一共 ${now.models.length} 个模型`),
                onError: (error) => shell.failed(error, "没能读到，请重试"),
              })
            }
          >
            看看有没有新模型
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
    <Row title="没说用谁写时">
      <Pick
        label={`没说用谁写时：${now?.name ?? ""}`}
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

function SourceModels({ source, models, first }: { source: ModelSourceState; models: ModelChoice[]; first: string }) {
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
        about={source.error ? undefined : `${source.model_count} 个，打开的排在选择列表最前面`}
        right={
          <>
            {models.length > LISTED ? <SearchBox label="搜模型" value={q} onChange={setQ} /> : null}
            {source.plugin_id ? (
              <IconButton icon="sliders" label={`${source.title} 的设置`} onClick={() => go(path("plugins", source.plugin_id!))} />
            ) : null}
          </>
        }
      />
      {source.error ? <p className="none bad">现在读不到：{source.error}</p> : null}
      {source.error && !models.length ? null : (
        <Card className="mlist" empty={words ? "没有找到" : "它没有列出模型"}>
          {shown.map((m) => (
            <Row key={m.id} title={<span className="mono">{m.title}</span>}>
              {m.id === first ? <span className="v">Bot 默认用</span> : null}
              <Switch
                label={`常用 ${m.title}`}
                on={m.usual}
                onChange={(usual) => void setUsual({ model: m.id, usual }).catch((error: unknown) => shell.failed(error, "没存上，请重试"))}
              />
            </Row>
          ))}
          {found.length > shown.length ? <p className="none pad">还有 {found.length - shown.length} 个，搜名字就能找到。</p> : null}
        </Card>
      )}
    </>
  );
}
