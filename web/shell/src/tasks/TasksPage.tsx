import { useState } from "react";
import { useAgents, useProjects } from "../api/queries";
import { useFollowedTasks, useTaskList } from "../api/tasks";
import type { TaskState } from "../api/types";
import { Page } from "../frame/Page";
import { go, useRoute } from "../frame/route";
import { useShell } from "../frame/shell";
import { useSettled } from "../hooks/useSettled";
import { Icon } from "../icons";
import { Pick, SearchBox } from "../ui/controls";
import { BotMark } from "../ui/marks";
import type { MenuEntry } from "../ui/Menu";
import { useSlidingRows } from "../ui/movement";
import { Card, Hero, Section, Tabs } from "../ui/rows";
import { dayName } from "../ui/when";
import { useTaskLine } from "./progress";
import { TaskLine } from "./TaskLine";

type Tab = "all" | TaskState | "archived";

const TABS: ReadonlyArray<{ id: Tab; label: string }> = [
  { id: "all", label: "全部" },
  { id: "waiting", label: "待确认" },
  { id: "running", label: "运行中" },
  { id: "done", label: "已完成" },
  { id: "archived", label: "已归档" },
];

/** Every task, by the day it was last set to work. */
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
          <SearchBox value={typed} onChange={setTyped} label="搜索任务" />
        </Hero>
        <Tabs
          label="任务状态"
          value={tab}
          onChange={(t) => go(t === "all" ? "tasks" : `tasks/${t}`)}
          tabs={TABS.map((t) => ({ ...t, count: count(t.id) }))}
        >
          <span className="sp" />
          <Pick label={who ? `Bot：${who.name}` : "Bot"} onOpen={pickBot}>
            {who ? <BotMark bot={who} /> : null}
            <span className="el">{who?.name ?? "Bot"}</span>
          </Pick>
          {projects.length ? (
            <Pick label={project ? `项目：${project}` : "项目"} onOpen={pickProject}>
              <span className="el">{project ?? "项目"}</span>
            </Pick>
          ) : null}
        </Tabs>
        <TaskDays tab={tab} q={q} bot={bot} project={project} />
      </div>
    </Page>
  );
}

function TaskDays({ tab, q, bot, project }: { tab: Tab; q: string; bot?: string; project?: string }) {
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
