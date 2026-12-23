import { useState, type ReactNode } from "react";
import { usePluginEvents } from "../api/plugins";
import { useModels, usePluginSettings, useSavePluginSettings, useSchedules, useSkills, useUpdateSchedule } from "../api/queries";
import { cjkSpace, type PluginDetail, type PluginSettings } from "../api/types";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { RuleRow, useRuleDialog } from "../rules/RuleRow";
import { Button, Switch } from "../ui/controls";
import { FieldRow, initialValues, type Field } from "../ui/fields";
import { BotMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import { ChannelRows } from "./ChannelRows";
import { EngineMachines, EngineModel } from "./EngineRows";
import { GrantRow } from "./GrantRow";
import { PLACES, type Manifest } from "./manifest";
import { stateOf } from "./state";
import { useGrants } from "./useGrants";
import { useShownViews } from "./useShownViews";

/**
 * Everything a plugin has, drawn from its manifest and from nothing else about
 * it. Without `plugin` it is one that is still being written.
 */
export function PluginBody({ manifest, plugin }: { manifest: Manifest; plugin?: PluginDetail }) {
  const live = plugin && stateOf(plugin) !== "off" ? plugin : undefined;
  return (
    <>
      {plugin ? <Settings manifest={manifest} plugin={plugin} /> : <DraftSettings manifest={manifest} />}
      {live?.worker ? <EngineMachines plugin={live} /> : null}
      {live?.channel ? <ChannelRows channel={live.channel} /> : null}
      <Abilities manifest={manifest} pluginId={live?.id} />
      <Brings manifest={manifest} plugin={live} />
      <Events manifest={manifest} pluginId={live?.id} />
      <Views manifest={manifest} pluginId={live?.id} />
      {live ? <Chores pluginId={live.id} /> : null}
    </>
  );
}

const ofPlugin = (manifest: Manifest) => (manifest.settings ?? []).filter((f) => f.scope !== "bot");
type Setting = Field & { advanced?: boolean };
const secretFields = (manifest: Manifest, stored: readonly string[] = []): Setting[] =>
  (manifest.secrets ?? []).map((s) => ({ ...s, type: "secret", stored: stored.includes(s.key) }));

function Settings({ manifest, plugin }: { manifest: Manifest; plugin: PluginDetail }) {
  const shell = useShell();
  const settings = usePluginSettings(plugin.id).data as PluginSettings | undefined;
  const save = useSavePluginSettings(plugin.id).mutateAsync;
  const values = (settings?.values ?? {}) as Record<string, unknown>;
  const [all, setAll] = useState(false);
  // A coding agent's model and strength have one box of their own.
  const fields: Setting[] = [
    ...ofPlugin(manifest).filter((f) => !plugin.worker || (f.key !== "model" && f.key !== "effort")),
    ...secretFields(manifest, settings?.secrets_configured),
  ];
  const seldom = fields.filter((f) => f.advanced);
  const model = plugin.enabled && !!plugin.worker;
  if (!settings || !(fields.length || model)) return null;
  const set = (f: Setting, value: unknown) =>
    // Empty text goes back to the default; an empty secret is deleted.
    void save({ [f.key]: value === "" && f.type !== "secret" ? null : value }).then(
      () => shell.toast("存好了"),
      (error: unknown) => shell.failed(error, "没存上，请重试"),
    );
  return (
    <Section title="设置">
      <Card>
        {model ? <EngineModel worker={plugin.worker!} /> : null}
        {(all ? fields : fields.filter((f) => !f.advanced)).map((f) => (
          <FieldRow key={f.key} field={f} value={values[f.key]} onChange={(v) => set(f, v)} />
        ))}
        {seldom.length ? (
          <div className="row">
            <Button kind="quiet" aria-expanded={all} onClick={() => setAll(!all)}>
              {all ? "收起不常改的" : `不常改的，还有 ${seldom.length} 项`}
            </Button>
          </div>
        ) : null}
      </Card>
    </Section>
  );
}

function DraftSettings({ manifest }: { manifest: Manifest }) {
  const fields = [...ofPlugin(manifest), ...secretFields(manifest)];
  const [typed, setTyped] = useState<Record<string, unknown>>({});
  if (!fields.length) return null;
  const values = { ...initialValues(fields), ...typed };
  return (
    <Section title="设置">
      <Card>
        {fields.map((f) => (
          <FieldRow key={`${f.key}-${f.type}`} field={f} value={values[f.key]} onChange={(v) => setTyped((all) => ({ ...all, [f.key]: v }))} />
        ))}
      </Card>
    </Section>
  );
}

function whoMay(action: NonNullable<Manifest["actions"]>[number]): string {
  const by = action.by ?? ["owner", "bot"];
  const who = by.length > 1 ? "你和 Bot 都能用" : by[0] === "owner" ? "只有你能用" : "Bot 用";
  return action.ask && by.includes("bot") ? `${who}，先问你` : who;
}

/** What can be done with it, and by which Bots. */
function Abilities({ manifest, pluginId }: { manifest: Manifest; pluginId?: string }) {
  const grants = useGrants()(pluginId ?? "");
  const actions = manifest.actions ?? [];
  const told = manifest.abilities ?? [];
  const limits = manifest.limits ?? [];
  if (!actions.length && !told.length && !limits.length && !grants.length) return null;
  return (
    <Section title="能做什么" about={grants.length ? "哪个 Bot 能用，点开可以细改" : undefined}>
      {actions.length || told.length || limits.length ? (
        <Card>
          {actions.map((a) => (
            <Row key={a.name} title={a.title}>
              <span className="v">{whoMay(a)}</span>
            </Row>
          ))}
          {actions.length ? null : told.map((t) => <Row key={t} title={t} />)}
          {limits.map((t) => (
            <Row key={t} className="less" title={t} />
          ))}
        </Card>
      ) : null}
      {grants.length ? (
        <Card>
          {grants.map(({ bot, plugin }) => (
            <GrantRow key={bot.id} bot={bot} plugin={plugin} title={bot.name} mark={<BotMark bot={bot} size="l" />} />
          ))}
        </Card>
      ) : null}
    </Section>
  );
}

/** Models, skills and file kinds it adds. */
function Brings({ manifest, plugin }: { manifest: Manifest; plugin?: PluginDetail }) {
  const sources = useModels().data?.sources.filter((s) => plugin && s.plugin_id === plugin.id) ?? [];
  const skills = useSkills().data?.items.filter((s) => plugin && s.plugin_id === plugin.id) ?? [];
  const rows: ReactNode[] = [];
  if (sources.length) {
    for (const s of sources) {
      rows.push(
        <Row key={s.id} title={`${s.model_count} 个模型`} about={s.error ? <span className="bad">{s.error}</span> : "哪些排在前面，在模型设置里定"}>
          <Button kind="quiet" onClick={() => go("set/model")}>
            去看
          </Button>
        </Row>,
      );
    }
  } else if (manifest.brings?.models?.length) rows.push(<Row key="models" title="模型" about="Bot 可以用它的模型" />);
  if (skills.length) {
    for (const s of skills) {
      rows.push(
        <Row key={s.id} title={cjkSpace(`技能：${s.title}`)} about={s.description}>
          <Button kind="quiet" onClick={() => go(path("skills", s.id))}>
            看步骤
          </Button>
        </Row>,
      );
    }
  } else for (const name of manifest.brings?.skills ?? []) rows.push(<Row key={name} title={cjkSpace(`技能：${name}`)} />);
  for (const o of manifest.brings?.openers ?? []) {
    rows.push(
      <Row key={o.name} title={cjkSpace(`能打开${o.title}`)} about="在右边看，也能写意见">
        <span className="v">{(o.extensions ?? []).map((e) => `.${e}`).join(" ")}</span>
      </Row>,
    );
  }
  if (!rows.length) return null;
  return (
    <Section title="带来什么" about={plugin ? undefined : "连接以后就有"}>
      <Card>{rows}</Card>
    </Section>
  );
}

/** What it reports, and which Bot does what about it. */
function Events({ manifest, pluginId }: { manifest: Manifest; pluginId?: string }) {
  const known = usePluginEvents().data?.items;
  const rules = useSchedules().data?.items.filter((s) => pluginId && s.event?.startsWith(`${pluginId}.`)) ?? [];
  const { open, dialog } = useRuleDialog();
  const events = manifest.events ?? [];
  if (!events.length) return null;
  return (
    <Section title="发生这些事时，叫 Bot 去办">
      <Card>
        {rules.map((r) => (
          <RuleRow key={r.id} rule={r} showBot />
        ))}
        {events.map((e) => {
          const id = `${pluginId}.${e.name}`;
          return (
            <Row key={e.name} title={e.title} about={e.description}>
              {pluginId && known?.some((k) => k.id === id) ? (
                <Button kind="quiet" icon="plus" onClick={() => open({ event: id })}>
                  交给 Bot
                </Button>
              ) : null}
            </Row>
          );
        })}
      </Card>
      {dialog}
    </Section>
  );
}

function Views({ manifest, pluginId }: { manifest: Manifest; pluginId?: string }) {
  const { shown, show } = useShownViews();
  const rows = (manifest.views ?? []).flatMap((v) => (v.places ?? []).map((place) => ({ ...v, place })));
  if (!rows.length) return null;
  return (
    <Section title="显示在哪里">
      <Card>
        {rows.map(({ name, title, place }) => (
          <Row key={`${name}@${place}`} title={title} about={PLACES[place]}>
            {pluginId ? (
              <Switch
                on={shown(`${pluginId}.${name}`, place)}
                label={`${title}显示在${PLACES[place]}`}
                onChange={(on) => show(`${pluginId}.${name}`, place, on)}
              />
            ) : null}
          </Row>
        ))}
      </Card>
    </Section>
  );
}

/** Its own work at set times. */
function Chores({ pluginId }: { pluginId: string }) {
  const shell = useShell();
  const rows = useSchedules().data?.items.filter((s) => s.kind === "job" && s.plugin_id === pluginId) ?? [];
  const update = useUpdateSchedule().mutateAsync;
  if (!rows.length) return null;
  return (
    <Section title="它自己定时做的">
      <Card>
        {rows.map((s) => (
          <Row key={s.id} title={s.title} about={s.when}>
            <Switch
              on={s.enabled}
              label={s.title}
              onChange={(enabled) => void update({ id: s.id, body: { enabled } }).catch((error: unknown) => shell.failed(error))}
            />
          </Row>
        ))}
      </Card>
    </Section>
  );
}
