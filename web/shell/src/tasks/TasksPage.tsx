import { useState } from "react";
import { useAgents, useProjects, useSchedules } from "../api/queries";
import { useFollowedTasks, useTaskList } from "../api/tasks";
import type { TaskState } from "../api/types";
import { Page } from "../frame/Page";
import { go, path, useRoute } from "../frame/route";
import { useShell } from "../frame/shell";
import { useSettled } from "../hooks/useSettled";
import { Icon } from "../icons";
import { Pick, SearchBox } from "../ui/controls";
import { BotMark } from "../ui/marks";
import type { MenuEntry } from "../ui/Menu";
import { useSlidingRows } from "../ui/movement";
import { Card, Hero, Section, Tabs } from "../ui/rows";
import { dayName, shortWhen } from "../ui/when";
import { useTaskLine } from "./progress";
import { TaskLine } from "./TaskLine";

type Tab = "all" | TaskState | "archived" | "auto";

const TABS: ReadonlyArray<{ id: Tab; label: string }> = [
  { id: "all", label: "全部" },
  { id: "waiting", label: "待确认" },
  { id: "running", label: "运行中" },
  { id: "done", label: "已完成" },
  { id: "archived", label: "已归档" },
  { id: "auto", label: "自动化" },
];

/** Every task, by the day it was last set to work, and what Bots do on their own. */
export function TasksPage() {
  const shell = useShell();
  const route = useRoute();
  const tab = TABS.find((t) => t.id === route.args[0])?.id ?? "all";
  const [typed, setTyped] = useState("");
  const q = useSettled(typed.trim(), 250);
  const [bot, setBot] = useState<string | undefined>(route.params.get("bot") ?? undefined);
  const [project, setProject] = useState<string | undefined>(route.params.get("project") ?? undefined);
  const bots = useAgents().data?.items ?? [];
  const projects = useProjects().data?.items ?? [];
  const followed = useFollowedTasks().data?.items;
  const rows = useSlidingRows<HTMLDivElement>();
  const count = (id: Tab) => (id === "waiting" || id === "running" ? followed?.filter((t) => t.state === id).length : undefined);

  const who = bots.find((b) => b.id === bot);
  const pickBot = (at: HTMLElement) =>
    shell.menu(at, [
      { label: "全部 Bot", on: !bot, run: () => setBot(undefined) },
      "-",
      ...bots.map((b) => ({ label: b.name, icon: <BotMark bot={b} />, on: b.id === bot, run: () => setBot(b.id) })),
    ]);
  const pickProject = (at: HTMLElement) =>
    shell.menu(
      at,
      [
        { label: "全部项目", on: !project, run: () => setProject(undefined) },
        "-",
        ...projects.map((p) => ({ label: p.id, icon: <Icon name="folder" />, on: p.id === project, run: () => setProject(p.id) })),
      ] as MenuEntry[],
      projects.length > 9 ? { find: "搜索项目" } : {},
    );

  return (
    <Page>
      <div className="page mid" ref={rows}>
        <Hero title="任务">
          <SearchBox value={typed} onChange={setTyped} label={tab === "auto" ? "搜索自动化" : "搜索任务"} />
        </Hero>
        <Tabs
          label="任务"
          value={tab}
          onChange={(t) => go(t === "all" ? "tasks" : `tasks/${t}`)}
          tabs={TABS.map((t) => ({ ...t, count: count(t.id) }))}
        >
          <span className="sp" />
          <Pick label={who ? `Bot：${who.name}` : "Bot"} onOpen={pickBot}>
            {who ? <BotMark bot={who} /> : null}
            <span className="el">{who?.name ?? "Bot"}</span>
          </Pick>
          {projects.length && tab !== "auto" ? (
            <Pick label={project ? `项目：${project}` : "项目"} onOpen={pickProject}>
              <span className="el">{project ?? "项目"}</span>
            </Pick>
          ) : null}
        </Tabs>
        {tab === "auto" ? <Automations q={q} bot={bot} /> : <TaskDays tab={tab} q={q} bot={bot} project={project} />}
      </div>
    </Page>
  );
}

function TaskDays({ tab, q, bot, project }: { tab: Exclude<Tab, "auto">; q: string; bot?: string; project?: string }) {
  const line = useTaskLine();
  const list = useTaskList({ ...(tab === "archived" ? { archived: true } : tab === "all" ? {} : { state: tab }), q, bot, project });
  const tasks = list.data?.pages.flatMap((p) => p.items) ?? [];
  const days = [...new Set(tasks.map((t) => dayName(t.started_at)))];
  if (list.data && !tasks.length) return <p className="none pad">{q || bot || project ? "无匹配结果" : "暂无任务"}</p>;
  return (
    <>
      {days.map((day) => (
        <Section key={day} title={day}>
          <Card>
            {tasks
              .filter((t) => dayName(t.started_at) === day)
              .map((t) => (
                <TaskLine key={t.id} task={t} line={line} />
              ))}
          </Card>
        </Section>
      ))}
      {list.hasNextPage ? (
        <button type="button" className="more" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          加载更多
        </button>
      ) : null}
    </>
  );
}

function Automations({ q, bot }: { q: string; bot?: string }) {
  const schedules = useSchedules().data?.items;
  const bots = useAgents().data?.items;
  const rows = schedules?.filter((s) => s.kind !== "job" && (!bot || s.agent_id === bot) && s.title.toLowerCase().includes(q.toLowerCase()));
  if (rows && !rows.length) return <p className="none pad">{q || bot ? "无匹配结果" : "暂无自动化"}</p>;
  return (
    <Card>
      {rows?.map((s) => (
        <button key={s.id} type="button" className="line tr" onClick={() => go(path("b", s.agent_id, "auto"))}>
          <Icon name={s.kind === "event" ? "plug" : "clock"} />
          <span className="x">
            <span className="el">{s.title}</span>
            <small className="el">{s.enabled ? s.when : "已停用"}</small>
          </span>
          <span className="mut">{s.last_run_at ? `上次运行 ${shortWhen(s.last_run_at)}` : "未运行"}</span>
          <BotMark bot={bots?.find((b) => b.id === s.agent_id)} />
        </button>
      ))}
    </Card>
  );
}
