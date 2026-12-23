import { useState, type MouseEvent, type ReactNode } from "react";
import { useOpenAsks, usePlugins, useTree } from "../api/queries";
import { useFollowedTasks, useTask } from "../api/tasks";
import type { Task } from "../api/types";
import { useBotMenu, useNewBot } from "../bots/useBotMenu";
import { Icon } from "../icons";
import { useAddProject } from "../projects/useAddProject";
import { useProjectMenu } from "../projects/useProjectMenu";
import { useShownViews } from "../plugins/useShownViews";
import { asksInChats, byUrgency, useTaskLine } from "../tasks/progress";
import { TaskMark } from "../tasks/TaskMark";
import { useTaskMenu } from "../tasks/useTaskMenu";
import { cx, IconButton } from "../ui/controls";
import { BotMark, Logo, PluginMark } from "../ui/marks";
import { useSlidingRows } from "../ui/movement";
import { go, path, useRoute } from "./route";
import { useShell } from "./shell";

const TASKS_SHOWN = 5;
const PROJECTS_SHOWN = 6;
const FOLDED_KEY = "prakta-folded";

function useFolded() {
  const [folded, setFolded] = useState<string[]>(() => (localStorage.getItem(FOLDED_KEY) ?? "").split(",").filter(Boolean));
  const toggle = (id: string) => {
    const next = folded.includes(id) ? folded.filter((x) => x !== id) : [...folded, id];
    localStorage.setItem(FOLDED_KEY, next.join(","));
    setFolded(next);
  };
  return { folded, toggle };
}

/** Everything under way first, then things that keep their place. */
export function LeftColumn() {
  const shell = useShell();
  const route = useRoute();
  const { folded, toggle } = useFolded();
  const tree = useTree().data;
  const asks = useOpenAsks().data?.items;
  const plugins = usePlugins().data?.items;
  const followed = useFollowedTasks().data?.items;
  const here = route.page === "t" ? route.args[0] : undefined;
  const opened = useTask(here).data;
  const line = useTaskLine();
  const pages = useShownViews().at("page");
  const taskMenu = useTaskMenu();
  const botMenu = useBotMenu();
  const newBot = useNewBot();
  const projectMenu = useProjectMenu();
  const addProject = useAddProject();
  const list = useSlidingRows<HTMLDivElement>();

  const under = [...(followed ?? [])].sort(byUrgency);
  if (opened && !opened.archived && !under.some((t) => t.id === opened.id)) under.push(opened);
  // The open task always has its row, whatever its rank.
  const at = under.findIndex((t) => t.id === here);
  const shown = at < TASKS_SHOWN ? under.slice(0, TASKS_SHOWN) : [...under.slice(0, TASKS_SHOWN - 1), under[at]!];
  const chatAsks = asksInChats(asks, followed);
  const projects = tree?.projects.map((p) => p.project) ?? [];

  const is = (page: string, ...args: string[]) => route.page === page && args.every((a, i) => route.args[i] === a);
  const context = (open: (at: { x: number; y: number }) => void) => (e: MouseEvent) => {
    e.preventDefault();
    open({ x: e.clientX, y: e.clientY });
  };

  return (
    <nav id="side" aria-label="左栏">
      <div className="brand">
        <Logo />
        Prakta
        <span className="sp" />
        <IconButton icon="search" label="搜索（Ctrl K）" onClick={shell.search} />
        <IconButton icon="side" label="收起左栏" onClick={shell.left.toggle} />
      </div>
      <div className="nav">
        <NavRow to="" icon={<Icon name="today" />} label="今天" current={is("today") || is("focus")}>
          {asks?.length ? (
            <span className="cnt" title={`${asks.length} 件事等你定`}>
              {asks.length}
            </span>
          ) : null}
        </NavRow>
        <NavRow to="new" icon={<Icon name="edit" />} label="新任务" current={is("new")} />
      </div>
      <div className="list" ref={list}>
        <Group id="tasks" label="进行中的任务" to="tasks" folded={folded} onFold={toggle}>
          {shown.map((t) => (
            <TaskRow key={t.id} task={t} line={line(t)} current={t.id === here} onContextMenu={context((p) => taskMenu(t, p))} />
          ))}
          <button type="button" className="more" onClick={() => go("tasks")}>
            {under.length > shown.length ? `还有 ${under.length - shown.length} 个，看全部任务` : "全部任务"}
          </button>
        </Group>
        <Group
          id="bots"
          label="Bot"
          to="bots"
          folded={folded}
          onFold={toggle}
          right={<IconButton small icon="plus" label="新建 Bot" onClick={() => void newBot()} />}
        >
          {tree?.agents.map(({ agent, busy, dm_unread }) => (
            <NavRow
              key={agent.id}
              to={path("b", agent.id)}
              icon={
                busy && !agent.paused ? (
                  <span className="busy">
                    <BotMark bot={agent} />
                  </span>
                ) : (
                  <BotMark bot={agent} />
                )
              }
              label={agent.name}
              current={is("b", agent.id)}
              onContextMenu={context((p) => botMenu(agent, p))}
            >
              {agent.paused ? (
                <span className="mut">停了</span>
              ) : chatAsks.has(agent.id) ? (
                <span className="dot wait" title="有人在等你定" />
              ) : dm_unread && !is("b", agent.id) ? (
                <span className="dot new" title="有新消息" />
              ) : null}
            </NavRow>
          ))}
        </Group>
        <Group
          id="plugins"
          label="插件"
          to="plugins"
          folded={folded}
          onFold={toggle}
          right={
            <>
              {plugins?.some((p) => p.enabled && p.error) ? <span className="dot err" title="有插件出了问题" /> : null}
              <IconButton small icon="plus" label="添加插件" onClick={() => go("plugins")} />
            </>
          }
        >
          {pages.map((v) => (
            <NavRow
              key={v.id}
              to={path("v", v.id)}
              icon={<PluginMark icon={v.icon} id={v.plugin_id} />}
              label={v.title}
              current={is("v", v.id)}
            />
          ))}
          {pages.length ? null : <p className="none">插件带来的页面放在这里</p>}
        </Group>
        <Group
          id="projects"
          label="项目"
          to="projects"
          folded={folded}
          onFold={toggle}
          right={<IconButton small icon="plus" label="添加项目" onClick={addProject.open} />}
        >
          {projects.slice(0, PROJECTS_SHOWN).map((p) => (
            <NavRow
              key={p.id}
              to={path("r", p.id)}
              icon={<Icon name="folder" />}
              label={p.id}
              current={is("r", p.id)}
              onContextMenu={context((at) => projectMenu(p, at))}
            />
          ))}
          {tree && projects.length + (tree.quiet_projects?.length ?? 0) > Math.min(projects.length, PROJECTS_SHOWN) ? (
            <button type="button" className="more" onClick={() => go("projects")}>
              全部 {projects.length + (tree.quiet_projects?.length ?? 0)} 个
            </button>
          ) : null}
          {tree && !projects.length && !tree.quiet_projects?.length ? <p className="none">代码放在哪，加进来就能让 Bot 改</p> : null}
        </Group>
      </div>
      <div className="foot">
        <NavRow to="set" icon={<Icon name="sliders" />} label="设置" current={is("set")} />
        <ThemeButton />
      </div>
      {addProject.dialog}
    </nav>
  );
}

function ThemeButton() {
  const shell = useShell();
  const dark = document.documentElement.dataset.theme === "dark";
  return <IconButton icon={dark ? "sun" : "moon"} label="切换深浅色" onClick={() => shell.setTheme(dark ? "light" : "dark")} />;
}

function Group({
  id,
  label,
  to,
  right,
  folded,
  onFold,
  children,
}: {
  id: string;
  label: string;
  to: string;
  right?: ReactNode;
  folded: string[];
  onFold: (id: string) => void;
  children: ReactNode;
}) {
  const open = !folded.includes(id);
  return (
    <section aria-label={label}>
      <div className="lh">
        <button type="button" aria-expanded={open} aria-label={`${open ? "收起" : "展开"}${label}`} onClick={() => onFold(id)}>
          <Icon name="chev" />
        </button>
        <button type="button" className="lt" onClick={() => go(to)}>
          {label}
        </button>
        <span className="sp" />
        {right}
      </div>
      {open ? children : null}
    </section>
  );
}

function NavRow({
  to,
  icon,
  label,
  current,
  onContextMenu,
  children,
}: {
  to: string;
  icon: ReactNode;
  label: string;
  current: boolean;
  onContextMenu?: (e: MouseEvent) => void;
  children?: ReactNode;
}) {
  return (
    <button type="button" className="nv" aria-current={current ? "page" : undefined} onClick={() => go(to)} onContextMenu={onContextMenu}>
      {icon}
      <span className="el">{label}</span>
      {children}
    </button>
  );
}

/** A task in a narrow list: how it stands, its title, what is going on. */
export function TaskRow({
  task,
  line,
  current,
  onContextMenu,
}: {
  task: Task;
  line: string;
  current?: boolean;
  onContextMenu?: (e: MouseEvent) => void;
}) {
  return (
    <button
      type="button"
      className="tk"
      data-row={task.id}
      aria-current={current ? "page" : undefined}
      onClick={() => go(path("t", task.id))}
      onContextMenu={onContextMenu}
    >
      <TaskMark task={task} />
      <span className="x">
        <span className="el">{task.title}</span>
        <small className={cx("el", task.state === "running" && "shim")}>{line}</small>
      </span>
    </button>
  );
}
