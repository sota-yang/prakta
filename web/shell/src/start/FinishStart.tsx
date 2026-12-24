import { useState } from "react";
import { useConnectPlugin, useFoundPlugins } from "../api/plugins";
import { useAgents, useGeneralSettings } from "../api/queries";
import { useSaveGeneral, useSetDefaultModel } from "../api/settings";
import type { Effort, ModelsConfig, PluginCheck } from "../api/types";
import { go, path } from "../frame/route";
import { reasonOf, useShell } from "../frame/shell";
import { ModelPick, type ModelValue } from "../models/ModelPick";
import { hereZone } from "../settings/zones";
import { Button, Switch } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import { StartStep } from "./StartPage";

/** `true` when it is on, else why it is not. */
type Result = "connecting" | true | { problem: string };

/** One that works through the owner's own chat account would read their chats at once. */
const asOwner = (found: PluginCheck) => !!found.plugin.brings?.includes("channels");

/** The model used when nobody says, and the plugins that work right away because this machine is signed in. */
export function FinishStart({ config, onBack }: { config: ModelsConfig; onBack: () => void }) {
  const shell = useShell();
  const main = useAgents().data?.items.find((b) => b.is_owner_assistant);
  const zone = useGeneralSettings().data?.timezone;
  const saveGeneral = useSaveGeneral().mutate;
  const setDefault = useSetDefaultModel().mutateAsync;
  const check = useConnectPlugin().mutateAsync;
  const looked = useFoundPlugins();
  const [first] = useState(!config.default_picked);
  const [chosen, setChosen] = useState<{ model?: string; effort?: Effort }>({});
  // What there was to begin with: once one is on, it is no longer among those to turn on.
  const [found, setFound] = useState<PluginCheck[]>();
  if (looked.data && !found) setFound(looked.data.items);
  const [flipped, setFlipped] = useState<ReadonlySet<string>>(new Set());
  const [results, setResults] = useState<Record<string, Result>>({});
  const [state, setState] = useState<"open" | "busy" | "over">("open");

  const picked = {
    model: chosen.model ?? ((first && config.suggested_model) || config.default_model),
    effort: chosen.effort ?? config.default_effort,
  };
  const wanted = (f: PluginCheck) => asOwner(f) === flipped.has(f.plugin.id);
  const choose = ({ model, effort }: ModelValue) => setChosen((now) => ({ model: model ?? now.model, effort: effort ?? now.effort }));
  const enter = () => go(main ? path("b", main.id) : "", { replace: true });

  const finish = async () => {
    // From here on this page stays for its results, though there is a default now.
    go("start", { replace: true });
    setState("busy");
    try {
      await setDefault(picked);
    } catch (error) {
      setState("open");
      return shell.failed(error, "保存失败，请重试");
    }
    // Days and quiet hours go by where the owner is, which the server cannot know.
    if (first && zone && zone !== hereZone()) saveGeneral({ timezone: hereZone() });
    let failed = false;
    for (const { plugin } of found?.filter(wanted) ?? []) {
      const tell = (result: Result) => setResults((all) => ({ ...all, [plugin.id]: result }));
      tell("connecting");
      const result = await check(plugin.id).then(
        (now) => (now.ok ? true : { problem: now.text }),
        (error: unknown) => ({ problem: reasonOf(error, "启用失败") }),
      );
      tell(result);
      failed ||= result !== true;
    }
    if (failed) setState("over");
    else enter();
  };

  return (
    <StartStep step={2} title="完成设置">
      <Card>
        <Row title="默认模型">
          <ModelPick value={{}} above={picked} disabled={state !== "open"} onChange={choose} />
        </Row>
      </Card>
      {looked.isPending || found?.length ? (
        <Section title="启用插件">
          <Card>
            {found?.map((f) => (
              <FoundRow
                key={f.plugin.id}
                found={f}
                on={wanted(f)}
                result={results[f.plugin.id]}
                disabled={state !== "open"}
                onFlip={() => setFlipped((now) => new Set(now.has(f.plugin.id) ? [...now].filter((id) => id !== f.plugin.id) : [...now, f.plugin.id]))}
              />
            )) ?? <p className="none pad">正在检测已登录的账号</p>}
          </Card>
        </Section>
      ) : null}
      <div className="acts mt c">
        {state === "over" ? (
          <Button kind="pri" size="lg" onClick={enter}>
            继续
          </Button>
        ) : (
          <>
            {first ? (
              <Button kind="quiet" size="lg" disabled={state !== "open"} onClick={onBack}>
                上一步
              </Button>
            ) : (
              <Button kind="quiet" size="lg" disabled={state !== "open"} onClick={() => go("set/about", { replace: true })}>
                取消
              </Button>
            )}
            <Button kind="pri" size="lg" busy={state === "busy"} disabled={looked.isPending} onClick={() => void finish()}>
              完成
            </Button>
          </>
        )}
      </div>
    </StartStep>
  );
}

function FoundRow({ found, on, result, disabled, onFlip }: { found: PluginCheck; on: boolean; result?: Result; disabled: boolean; onFlip: () => void }) {
  const { plugin, account } = found;
  const about = [account ? `账号 ${account}` : found.text, asOwner(found) ? "启用后可读取该账号的消息" : ""].filter(Boolean).join("，");
  const problem = typeof result === "object" ? result.problem : "";
  return (
    <Row icon={<PluginMark icon={plugin.icon} id={plugin.id} size="l" />} title={plugin.name} about={problem ? <span className="bad">{problem}</span> : about}>
      {result ? (
        <span className={problem ? "v bad" : result === true ? "v ok" : "v"} role="status">
          {problem ? "失败" : result === true ? "已启用" : "连接中"}
        </span>
      ) : (
        <Switch on={on} label={`启用 ${plugin.name}`} disabled={disabled} onChange={onFlip} />
      )}
    </Row>
  );
}
