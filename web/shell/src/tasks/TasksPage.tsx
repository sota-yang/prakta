import { useMemo, useState } from "react";
import { useAgents, useProjects, useSchedules } from "../api/queries";
import { useFollowedTasks, useTaskList } from "../api/tasks";
import type { Task } from "../api/types";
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

type Tab = "open" | "done" | "runs" | "archived";
const TABS: Tab[] = ["open", "done", "runs", "archived"];

/** Every task: what is under way, what is over, by who did it and where. */
export function TasksPage() {
  const shell = useShell();
  const route = useRoute();
  const tab = TABS.find((t) => t === route.args[0]) ?? "open";
  const [typed, setTyped] = useState("");
  const q = useSettled(typed.trim(), 250);
  const [bot, setBot] = useState<string | undefined>(route.params.get("bot") ?? undefined);
  const [project, setProject] = useState<string | undefined>(route.params.get("project") ?? undefined);
  const bots = useAgents().data?.items ?? [];
  const projects = useProjects().data?.items ?? [];
  const followed = useFollowedTasks().data?.items;
  const rows = useSlidingRows<HTMLDivElement>();

  const open = useMemo(() => {
    const words = q.toLowerCase();
    return (followed ?? []).filter(
      (t) =>
        !t.archived &&
        (!bot || t.bot_id === bot) &&
        (!project || t.project_id === project) &&
        (!words || `${t.title} ${t.goal} ${t.result ?? ""}`.toLowerCase().includes(words)),
    );
  }, [bot, followed, project, q]);

  const who = bots.find((b) => b.id === bot);
  const pickBot = (at: HTMLElement) =>
    shell.menu(at, [
      ...bots.map((b) => ({ label: b.name, icon: <BotMark bot={b} />, on: b.id === bot, run: () => setBot(b.id) })),
      ...(bot ? (["-", { label: "谁做的都看", run: () => setBot(undefined) }] as MenuEntry[]) : []),
    ]);
  const pickProject = (at: HTMLElement) =>
    shell.menu(
      at,
      [
        ...projects.map((p) => ({ label: p.id, icon: <Icon name="folder" />, on: p.id === project, run: () => setProject(p.id) })),
        ...(project ? (["-", { label: "哪个项目都看", run: () => setProject(undefined) }] as MenuEntry[]) : []),
      ],
      projects.length > 9 ? { find: "搜项目" } : {},
    );

  return (
    <Page>
      <div className="page mid" ref={rows}>
        <Hero title="任务">
          <SearchBox value={typed} onChange={setTyped} label="搜任务和结果" />
        </Hero>
        <Tabs
          label="哪些任务"
          value={tab}
          onChange={(t) => go(path("tasks", t))}
          tabs={[
            { id: "open", label: "进行中", count: followed?.filter((t) => !t.archived).length },
            { id: "done", label: "做完的" },
            { id: "runs", label: "定时跑的" },
            { id: "archived", label: "已归档" },
          ]}
        >
          <span className="sp" />
          {tab === "runs" ? null : (
            <>
              <Pick label="谁做的" onOpen={pickBot}>
                {who ? <BotMark bot={who} /> : null}
                <span className="el">{who?.name ?? "谁做的"}</span>
              </Pick>
              {projects.length ? (
                <Pick label="哪个项目" onOpen={pickProject}>
                  <span className="el">{project ?? "哪个项目"}</span>
                </Pick>
              ) : null}
            </>
          )}
        </Tabs>
        {tab === "open" ? (
          <OpenTasks tasks={open} loaded={!!followed} narrowed={!!(q || bot || project)} />
        ) : tab === "runs" ? (
          <Runs />
        ) : (
          <PastTasks archived={tab === "archived"} q={q} bot={bot} project={project} />
        )}
      </div>
    </Page>
  );
}

function OpenTasks({ tasks, loaded, narrowed }: { tasks: Task[]; loaded: boolean; narrowed: boolean }) {
  const line = useTaskLine();
  const groups: Array<[string, Task[]]> = [
    ["等你定", tasks.filter((t) => t.state === "waiting")],
    ["正在做", tasks.filter((t) => t.state === "running")],
    ["做完了，你还没看", tasks.filter((t) => t.state === "done" && !t.seen)],
    ["放在最前面的", tasks.filter((t) => t.state === "done" && t.seen)],
  ];
  if (loaded && !tasks.length) return <p className="none pad">{narrowed ? "没有找到" : "没有进行中的任务"}</p>;
  return groups
    .filter(([, list]) => list.length)
    .map(([title, list]) => (
      <Section key={title} title={title} about={String(list.length)}>
        <Card>
          {list.map((t) => (
            <TaskLine key={t.id} task={t} line={line} inProject={false} />
          ))}
        </Card>
      </Section>
    ));
}

function PastTasks({ archived, q, bot, project }: { archived: boolean; q: string; bot?: string; project?: string }) {
  const line = useTaskLine();
  const list = useTaskList({ ...(archived ? { archived: true } : { state: "done" as const }), q, bot, project });
  const tasks = list.data?.pages.flatMap((p) => p.items) ?? [];
  const days = [...new Set(tasks.map((t) => dayName(t.updated_at)))];
  if (list.data && !tasks.length) return <p className="none pad">{q || bot || project ? "没有找到" : archived ? "没有归档的任务" : "还没有做完的任务"}</p>;
  return (
    <>
      {days.map((day) => (
        <Section key={day} title={day}>
          <Card>
            {tasks
              .filter((t) => dayName(t.updated_at) === day)
              .map((t) => (
                <TaskLine key={t.id} task={t} line={line} />
              ))}
          </Card>
        </Section>
      ))}
      {list.hasNextPage ? (
        <button type="button" className="more" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          再往前看
        </button>
      ) : null}
    </>
  );
}

/** What Bots do on their own, at a time or when something happens. */
function Runs() {
  const schedules = useSchedules().data?.items;
  const bots = useAgents().data?.items;
  const jobs = (schedules ?? []).filter((s) => s.kind !== "job");
  if (schedules && !jobs.length) return <p className="none pad">还没有。跟 Bot 说“每天早上 8 点半做什么”，它就会加上。</p>;
  return (
    <Card>
      {jobs.map((s) => (
        <button key={s.id} type="button" className="line tr" onClick={() => go(path("b", s.agent_id, "auto"))}>
          <Icon name={s.kind === "event" ? "plug" : "clock"} />
          <span className="x">
            <span className="el">{s.title}</span>
            <small className="el">{s.enabled ? s.when : "停了"}</small>
          </span>
          <span className="mut">{s.last_run_at ? `上次 ${shortWhen(s.last_run_at)}` : "还没跑过"}</span>
          <BotMark bot={bots?.find((b) => b.id === s.agent_id)} />
        </button>
      ))}
    </Card>
  );
}
