import { useState, type ReactNode } from "react";
import { usePluginEvents } from "../api/plugins";
import { useModels, usePluginSettings, useSavePluginSettings, useSchedules, useSkills, useUpdateSchedule } from "../api/queries";
import { cjkSpace, type PluginDetail, type PluginSettings } from "../api/types";
import { fromHere, go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { RuleRow, useRuleDialog } from "../rules/RuleRow";
import { Icon } from "../icons";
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
      {live?.channels?.length ? <ChannelRows channels={live.channels} /> : null}
      <Abilities manifest={manifest} />
      {live ? <Access pluginId={live.id} /> : null}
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
  const [open, setOpen] = useState(false);
  // A coding agent's model and strength have one box of their own.
  const fields: Setting[] = [
    ...ofPlugin(manifest).filter((f) => !plugin.worker || (f.key !== "model" && f.key !== "effort")),
    ...secretFields(manifest, settings?.secrets_configured),
  ];
  // One that finds out by itself whether it works needs nobody to fill in what is optional.
  const quiet = plugin.included || !!plugin.worker || !!manifest.setup?.check;
  const folded = fields.filter((f) => !f.required && (f.advanced || quiet));
  const model = plugin.enabled && !!plugin.worker;
  if (!settings || !(fields.length || model)) return null;
  const set = (f: Setting, value: unknown) =>
    // Empty text goes back to the default; an empty secret is deleted.
    void save({ [f.key]: value === "" && f.type !== "secret" ? null : value }).then(
      () => shell.toast("已保存"),
      (error: unknown) => shell.failed(error, "保存失败，请重试"),
    );
  const row = (f: Setting) => <FieldRow key={f.key} field={f} value={values[f.key]} onChange={(v) => set(f, v)} />;
  return (
    <Section title="设置">
      <Card>
        {model ? <EngineModel worker={plugin.worker!} /> : null}
        {fields.filter((f) => !folded.includes(f)).map(row)}
        {folded.length ? (
          <div className="row plugrow">
            <button type="button" className="exp" aria-expanded={open} onClick={() => setOpen(!open)}>
              <span className="x">高级设置</span>
              <Icon name="chev" />
            </button>
          </div>
        ) : null}
        {open ? folded.map(row) : null}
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
  return [by.length > 1 ? "" : by[0] === "owner" ? "仅手动执行" : "仅 Bot 执行", action.ask && by.includes("bot") ? "需确认" : ""].filter(Boolean).join("，");
}

/** What can be done with it. */
function Abilities({ manifest }: { manifest: Manifest }) {
  const actions = manifest.actions ?? [];
  const told = manifest.abilities ?? [];
  const limits = manifest.limits ?? [];
  if (!actions.length && !told.length && !limits.length) return null;
  return (
    <Section title="功能">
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
    </Section>
  );
}

/** Which Bots may use it, and how far. */
function Access({ pluginId }: { pluginId: string }) {
  const grants = useGrants()(pluginId);
  if (!grants.length) return null;
  return (
    <Section title="访问权限">
      <Card>
        {grants.map(({ bot, plugin }) => (
          <GrantRow key={bot.id} bot={bot} plugin={plugin} title={bot.name} mark={<BotMark bot={bot} size="l" />} />
        ))}
      </Card>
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
        <Row key={s.id} title={`${s.model_count} 个模型`} about={s.error ? <span className="bad">{s.error}</span> : null}>
          <Button kind="quiet" onClick={() => go("set/model")}>
            查看
          </Button>
        </Row>,
      );
    }
  } else if (manifest.brings?.models?.length) rows.push(<Row key="models" title="模型" />);
  if (skills.length) {
    for (const s of skills) {
      rows.push(
        <Row key={s.id} title={cjkSpace(`技能：${s.title}`)} about={s.description}>
          <Button kind="quiet" onClick={() => go(fromHere(path("skills", s.id)))}>
            查看
          </Button>
        </Row>,
      );
    }
  } else for (const name of manifest.brings?.skills ?? []) rows.push(<Row key={name} title={cjkSpace(`技能：${name}`)} />);
  for (const o of manifest.brings?.openers ?? []) {
    rows.push(
      <Row key={o.name} title={cjkSpace(`打开${o.title}`)}>
        <span className="v">{(o.extensions ?? []).map((e) => `.${e}`).join(" ")}</span>
      </Row>,
    );
  }
  if (!rows.length) return null;
  return (
    <Section title="提供的能力">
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
    <Section title="触发事件">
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
                  添加自动化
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
    <Section title="显示位置">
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
    <Section title="定时任务">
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
