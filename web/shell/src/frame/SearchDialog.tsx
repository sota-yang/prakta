import { useMemo, useState, type ReactNode } from "react";
import { useActions } from "../api/plugins";
import { useAgents, usePlugins, useProjects, useSearch, useSkills } from "../api/queries";
import { useSettled } from "../hooks/useSettled";
import { Icon } from "../icons";
import { useStartAction } from "../plugins/useStartAction";
import { Dialog } from "../ui/Dialog";
import { BotMark, PluginMark } from "../ui/marks";
import { go, path } from "./route";

interface Hit {
  key: string;
  label: string;
  kind: string;
  icon: ReactNode;
  run: () => void;
}

const SHOWN = 9;

/** Finds a task, a conversation, a Bot, a project, a plugin or something to do. */
export function SearchDialog({ onClose }: { onClose: () => void }) {
  const [typed, setTyped] = useState("");
  const q = typed.trim();
  const bots = useAgents().data?.items;
  const projects = useProjects().data?.items;
  const plugins = usePlugins().data?.items;
  const skills = useSkills().data?.items;
  const actions = useActions().data?.items;
  const { start } = useStartAction();
  const found = useSearch(useSettled(q, 200)).data;

  const local = useMemo<Hit[]>(() => {
    const page = (key: string, label: string, kind: string, icon: ReactNode, to: string): Hit => ({ key, label, kind, icon, run: () => go(to) });
    return [
      ...(bots ?? []).map((b) => page(`b/${b.id}`, b.name, "Bot", <BotMark bot={b} />, path("b", b.id))),
      ...(projects ?? []).map((p) => page(`r/${p.id}`, p.id, "项目", <Icon name="folder" />, path("r", p.id))),
      ...(plugins ?? []).map((p) => page(`p/${p.id}`, p.name, "插件", <PluginMark icon={p.icon} id={p.id} />, path("plugins", p.id))),
      ...(skills ?? []).map((s) => page(`s/${s.id}`, s.name, "技能", <Icon name="skill" />, path("skills", s.id))),
      ...(actions ?? [])
        .filter((a) => a.by.includes("owner"))
        .map((a) => ({
          key: `a/${a.id}`,
          label: a.title,
          kind: plugins?.find((p) => p.id === a.plugin_id)?.name ?? "操作",
          icon: <PluginMark icon={a.icon} id={a.plugin_id} />,
          run: () => void start({ action: a.id }),
        })),
      page("new", "新任务", "操作", <Icon name="edit" />, "new"),
      page("tasks", "全部任务", "操作", <Icon name="model" />, "tasks"),
      page("set", "设置", "操作", <Icon name="sliders" />, "set"),
    ];
  }, [actions, bots, plugins, projects, skills, start]);

  const conversations = (found?.items ?? []).map<Hit>((i) => ({
    key: `c/${i.id}`,
    label: i.title,
    kind: i.subtitle || "对话",
    icon: <Icon name="doc" />,
    run: () => go(path("c", i.id)),
  }));
  const words = q.toLowerCase();
  const hits = [...(words ? conversations : []), ...local.filter((h) => `${h.label} ${h.kind}`.toLowerCase().includes(words))].slice(0, SHOWN);
  const pick = (hit: Hit) => {
    onClose();
    hit.run();
  };

  return (
    <Dialog label="搜索" className="pal" onClose={onClose}>
      <input
        value={typed}
        placeholder="找任务、对话、Bot、技能、插件，或者一个操作"
        aria-label="搜索"
        onChange={(e) => setTyped(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing && hits[0]) pick(hits[0]);
          if (e.key === "ArrowDown") {
            e.preventDefault();
            e.currentTarget.parentElement?.querySelector<HTMLElement>("button")?.focus();
          }
        }}
      />
      {hits.map((h) => (
        <button
          key={h.key}
          type="button"
          onClick={() => pick(h)}
          onKeyDown={(e) => {
            const to = e.key === "ArrowDown" ? e.currentTarget.nextElementSibling : e.key === "ArrowUp" ? e.currentTarget.previousElementSibling : null;
            if (!(to instanceof HTMLElement)) return;
            e.preventDefault();
            to.focus();
          }}
        >
          {h.icon}
          <span className="x el">{h.label}</span>
          <span className="mut">{h.kind}</span>
        </button>
      ))}
      {q && !hits.length ? <p className="none pad">没有找到</p> : null}
    </Dialog>
  );
}
