import { useState } from "react";
import { Icon, type IconName } from "../icons";
import type { ActorRef, Session, Tree, TreeAgent, TreeAgentSession, TreeProject, TreeProjectBranch } from "../api/types";
import { workspaceKey, workspaceRefOf, workspaceRouteBranch } from "../app/router";
import { Aic, LogoMark } from "./Avatar";
import { StateGlyph } from "./StateGlyph";
import { DiffStat, RowIcon, TreeRow, Twisty } from "./tree";
import { IconButton } from "./controls";
import type { MenuItem } from "./Menu";

export interface SidebarProps {
  activeKey: string;
  /** Session id named by the workspace `?session=` param, for sub-row highlight. */
  activeSessionId?: string;
  tree: Tree;
  /** Worker id -> display actor (for branch rows). */
  workerActor: (id: string | null | undefined) => ActorRef | undefined;
  /** Full session record, for what tree rows do not carry (schedule trigger, own terminal). */
  sessionOf?: (id: string) => Session | undefined;
  mainMachineId?: string;
  openAgents: Record<string, boolean>;
  openProjects: Record<string, boolean>;
  openIdle: Record<string, boolean>;
  quietOpen: boolean;
  dark: boolean;
  onGo: (key: string) => void;
  onOpenSession: (id: string) => void;
  /** Open a workspace focused on one of its sessions (`?session=`). */
  onOpenWorkspaceSession: (projectId: string, branch: string, sessionId: string) => void;
  /** A workspace row's right-click / ⋯ menu. */
  onWorkspaceMenu?: (anchor: HTMLElement, projectId: string, branch: TreeProjectBranch) => void;
  onOpenAgent: (agentId: string) => void;
  /** A Bot row's right-click / ⋯ menu. */
  onAgentMenu?: (anchor: HTMLElement, agentId: string) => void;
  /** A new conversation with one Bot (its row's hover +). */
  onNewWithAgent?: (agentId: string) => void;
  /** A conversation row's menu under a Bot; `read` toggles its read state. */
  onChatMenu?: (anchor: HTMLElement, session: TreeAgentSession, read: { unread: boolean; onToggle: () => void }) => void;
  /** A scheduled run's menu (it acts on the schedule); only for runs `hasSchedule` finds one for. */
  onScheduleMenu?: (anchor: HTMLElement, session: TreeAgentSession) => void;
  hasSchedule?: (sessionId: string) => boolean;
  /** A project row's right-click / ⋯ menu. */
  onProjectMenu?: (anchor: HTMLElement, projectId: string) => void;
  onToggleAgent: (id: string) => void;
  onToggleProject: (id: string) => void;
  onToggleIdle: (id: string) => void;
  onToggleQuiet: () => void;
  onNew: (projectId?: string) => void;
  onNewAgent: () => void;
  onAddProject: () => void;
  onPalette: (query?: string) => void;
  onOpenPlugins: () => void;
  onOpenSettings: () => void;
  onToggleTheme: () => void;
  /** Opens a row menu (the shell's `menu`). */
  onMenu?: (el: HTMLElement, items: MenuItem[]) => void;
  onMarkRead?: (sessionId: string, read: boolean) => void;
  /** Sessions on screen are read as they change: their rows show read. */
  onScreen?: (sessionId: string) => boolean;
  /** 只看有动静的: only unread, waiting and running rows. */
  activeOnly?: boolean;
  onToggleActiveOnly?: () => void;
}

/** The prototype separates a branch row's "who" from its state with an ideographic space. */
const WIDE_SPACE = String.fromCharCode(0x3000);

export function agentActor(a: TreeAgent["agent"]): ActorRef {
  return { kind: "agent", id: a.id, name: a.name, color: a.color, icon: a.icon };
}

/**
 * Left tree sidebar (prototype `renderSide`, L1562), drawn from `GET /api/tree`.
 * Pure props; all navigation is reported upward.
 */
export function Sidebar(p: SidebarProps) {
  const tree = p.activeOnly ? livelyTree(p.tree, p.onScreen) : p.tree;
  const active = tree.projects.filter((pr) => pr.project.tier !== "quiet");
  const quiet = tree.quiet_projects ?? [];
  return (
    <aside className="side" id="side">
      <div className="brand">
        <LogoMark />
        <span>Prakta</span>
        {p.onToggleActiveOnly ? (
          <IconButton
            icon="filter"
            label="只看有更新的"
            active={!!p.activeOnly}
            aria-pressed={!!p.activeOnly}
            onClick={p.onToggleActiveOnly}
          />
        ) : null}
      </div>
      <button type="button" className="newchat" onClick={() => p.onNew()}>
        <Icon name="edit" />
        <span>新建对话</span>
        <span className="kbd">{modKey}⇧O</span>
      </button>
      <button type="button" className="find" onClick={() => p.onPalette("")}>
        <Icon name="search" />
        <span>搜索</span>
        <span className="kbd">{modKey}K</span>
      </button>
      <div className="tree">
        <TreeRow active={p.activeKey === "home"} onClick={() => p.onGo("home")}>
          <Icon name="inbox" />
          <span className="nm">总览</span>
          <span className="rt">{p.tree.open_ask_count ? <span className="n">{p.tree.open_ask_count}</span> : null}</span>
        </TreeRow>

        <div className="sec">
          Bot
          <IconButton icon="plus" size="sec" label="新建 Bot" onClick={p.onNewAgent} />
        </div>
        {tree.agents.map((a) => (
          <AgentRow key={a.agent.id} model={a} {...p} />
        ))}

        <div className="sec">
          项目
          <IconButton icon="plus" size="sec" label="添加项目" onClick={p.onAddProject} />
        </div>
        {active.map((pr) => (
          <ProjectRow key={pr.project.id} project={pr} {...p} />
        ))}

        {quiet.length ? (
          <TreeRow more style={{ paddingLeft: 30 }} ariaExpanded={p.quietOpen} onClick={p.onToggleQuiet}>
            其他 {quiet.length} 个
          </TreeRow>
        ) : null}
        {p.quietOpen
          ? quiet.map((q) => (
              <TreeRow
                key={q.id}
                sub
                onClick={() => p.onNew(q.id)}
                onMenu={p.onProjectMenu ? (el) => p.onProjectMenu!(el, q.id) : undefined}
              >
                <span className="nm">
                  {q.id}
                  {q.machine_id && q.machine_id !== p.mainMachineId ? (
                    <span className="mtag">{q.machine_name ?? q.machine_id}</span>
                  ) : null}
                </span>
                <span className="rt">{q.last_active_display ?? ""}</span>
              </TreeRow>
            ))
          : null}
      </div>
      <div className="foot">
        <button type="button" className={`lk${p.activeKey === "plug" ? " on" : ""}`} onClick={p.onOpenPlugins}>
          <Icon name="plug" />
          插件
          {p.tree.plugin_error ? <span className="st err" /> : null}
        </button>
        <button type="button" className={`lk${p.activeKey === "set" ? " on" : ""}`} onClick={p.onOpenSettings}>
          <Icon name="sliders" />
          设置
        </button>
        <span className="sp" />
        <IconButton icon={p.dark ? "sun" : "moon"} label="切换深色/浅色" onClick={p.onToggleTheme} />
      </div>
    </aside>
  );
}

/** The bold-with-a-dot state a row shows. */
function shownUnread(p: Pick<SidebarProps, "onScreen">, s: TreeAgentSession): boolean {
  return !!s.unread && !p.onScreen?.(s.id);
}

/**
 * The tree with only unread, waiting and running rows (and what is on
 * screen, so opening a row does not drop it); the 总览 row and section
 * headers stay.
 */
export function livelyTree(tree: Tree, onScreen?: (sessionId: string) => boolean): Tree {
  const lively = (s: TreeAgentSession) =>
    !!s.unread || s.status === "waiting" || s.status === "running" || !!onScreen?.(s.id);
  const agents = tree.agents
    .map((a) => ({
      ...a,
      sessions: a.sessions.filter((s) => s.id !== a.agent.dm_session_id && lively(s)),
      overflow_count: 0,
    }))
    .filter((a) => a.sessions.length > 0 || a.dm_unread || a.open_asks > 0 || a.busy);
  const projects = tree.projects
    .map((pr) => ({
      ...pr,
      branches: pr.branches.flatMap((b) => {
        const sessions = (b.sessions?.length ? b.sessions : b.session ? [b.session] : []).filter(lively);
        return sessions.length ? [{ ...b, session: sessions[0], sessions }] : [];
      }),
    }))
    .filter((pr) => pr.branches.length > 0);
  return { ...tree, agents, projects, quiet_projects: [] };
}

/** The 标为已读 / 标为未读 menu of a conversation row. */
function readMenu(p: SidebarProps, s: TreeAgentSession): ((el: HTMLElement) => void) | undefined {
  const { onMenu, onMarkRead } = p;
  if (!onMenu || !onMarkRead) return undefined;
  const unread = shownUnread(p, s);
  return (el) => onMenu(el, [{ label: unread ? "标为已读" : "标为未读", onPick: () => onMarkRead(s.id, unread) }]);
}

/** A Bot's conversation row: its read state plus, for a channel chat, the binding. */
function chatMenu(p: SidebarProps, s: TreeAgentSession): ((el: HTMLElement) => void) | undefined {
  const { onChatMenu, onMarkRead } = p;
  if (!onChatMenu || !onMarkRead) return readMenu(p, s);
  const unread = shownUnread(p, s);
  return (el) => onChatMenu(el, s, { unread, onToggle: () => onMarkRead(s.id, unread) });
}

const modKey = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl ";

function AgentRow({ model: a, ...p }: SidebarProps & { model: TreeAgent }) {
  const actor = agentActor(a.agent);
  const dm = a.agent.dm_session_id;
  const scheduled = a.scheduled_sessions ?? [];
  const [scheduledOpen, setScheduledOpen] = useState(false);
  const chatsAll = a.sessions.filter((s) => s.id !== dm);
  const chats = chatsAll.slice(0, Math.max(0, chatsAll.length - (a.overflow_count ?? 0)));
  // Workers live under their branch workspace (one worktree hosts many); the
  // agent section lists conversations only, so worker rows are not double-listed.
  const has = !!dm || chats.length > 0 || scheduled.length > 0;
  const open = !!p.openAgents[a.agent.id] && has;
  const dmActive = !!dm && p.activeKey === `s:${dm}`;
  // Unfolded, the pinned 主对话 row carries the highlight instead.
  const isActive = dmActive && !open;
  const unread = (!!a.dm_unread && !(dm && p.onScreen?.(dm))) || chatsAll.some((s) => shownUnread(p, s));
  return (
    <>
      <div
        className={`row${open ? " open" : ""}${isActive ? " on" : ""}${unread ? " unread" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) p.onOpenAgent(a.agent.id);
        }}
        onContextMenu={
          p.onAgentMenu
            ? (e) => {
                e.preventDefault();
                p.onAgentMenu!(e.currentTarget, a.agent.id);
              }
            : undefined
        }
      >
        <div
          className="row-main"
          role="button"
          tabIndex={0}
          aria-expanded={has ? open : undefined}
          aria-description={unread ? "未读" : undefined}
          onClick={() => p.onOpenAgent(a.agent.id)}
          onKeyDown={(e) => {
            if (e.target !== e.currentTarget || (e.key !== "Enter" && e.key !== " ")) return;
            e.preventDefault();
            // Enter keeps its original open action; both keys can unfold the conversations.
            if (has) p.onToggleAgent(a.agent.id);
            if (e.key === "Enter" || !has) p.onOpenAgent(a.agent.id);
          }}
        >
          <Twisty has={has} onClick={() => p.onToggleAgent(a.agent.id)} />
          <Aic actor={actor} />
          <span className="nm">{a.agent.name}</span>
        </div>
        <span className="rt">
          {p.onNewWithAgent ? (
            <IconButton
              icon="plus"
              size="hov"
              className="hov"
              label="新建对话"
              onClick={() => p.onNewWithAgent!(a.agent.id)}
            />
          ) : null}
          {p.onAgentMenu ? (
            <IconButton
              icon="more"
              size="hov"
              className="hov"
              label="更多操作"
              onClick={(e) => p.onAgentMenu!(e.currentTarget, a.agent.id)}
            />
          ) : null}
          {a.open_asks ? <span className="n cnt">{a.open_asks}</span> : a.busy ? <StateGlyph state="run" /> : null}
        </span>
      </div>
      {open && dm ? (
        <TreeRow sub active={dmActive} onClick={() => p.onOpenSession(dm)}>
          <StateGlyph state={p.sessionOf?.(dm)?.status ?? a.sessions.find((s) => s.id === dm)?.status ?? "idle"} />
          <RowIcon name="web" />
          <span className="nm">主对话</span>
          <span className="rt" />
        </TreeRow>
      ) : null}
      {open
        ? chats.map((s) => (
            <TreeRow
              key={s.id}
              sub
              active={p.activeKey === `s:${s.id}`}
              unread={shownUnread(p, s)}
              onClick={() => p.onOpenSession(s.id)}
              onMenu={chatMenu(p, s)}
            >
              <StateGlyph state={s.status} />
              <RowIcon name={chatIcon(s, p.sessionOf?.(s.id))} />
              <span className="nm">{s.title}</span>
              <span className="rt">{s.time_label ?? ""}</span>
            </TreeRow>
          ))
        : null}
      {open && scheduled.length ? (
        <TreeRow sub ariaExpanded={scheduledOpen} onClick={() => setScheduledOpen((v) => !v)}>
          <StateGlyph state={scheduled.some((s) => s.status === "running") ? "running" : "idle"} />
          <RowIcon name="clock" />
          <span className="nm">定时 {scheduled.length}</span>
          <span className="rt" />
        </TreeRow>
      ) : null}
      {open && scheduledOpen
        ? scheduled.map((s) => (
            <TreeRow
              key={s.id}
              sub
              className="sched"
              active={p.activeKey === `s:${s.id}`}
              onClick={() => p.onOpenSession(s.id)}
              onMenu={p.onScheduleMenu && p.hasSchedule?.(s.id) ? (el) => p.onScheduleMenu!(el, s) : undefined}
            >
              <StateGlyph state={s.status} />
              <span className="nm">{s.title}</span>
              <span className="rt">{s.time_label ?? ""}</span>
            </TreeRow>
          ))
        : null}
      {open && (a.overflow_count ?? 0) > 0 ? (
        <TreeRow more onClick={() => p.onPalette(a.agent.name)}>
          更多 {a.overflow_count} 个对话
        </TreeRow>
      ) : null}
    </>
  );
}

function chatIcon(s: TreeAgentSession, full?: Session): IconName {
  if (full && (full.trigger || full.place.kind === "job")) return "clock";
  const ch = s.icon ?? s.channel;
  if (ch === "tg" || ch === "tg-own" || ch === "fs" || ch === "fs-own" || ch === "clock") return ch;
  if (ch === "schedule" || ch === "job") return "clock";
  return "web";
}

function ProjectRow({
  project: pr,
  ...p
}: SidebarProps & { project: TreeProject }) {
  const id = pr.project.id;
  const open = !!p.openProjects[id];
  const live = pr.branches.filter((b) => b.listed_as === "live");
  const idle = pr.branches.filter((b) => b.listed_as !== "live");
  // Run-bearing workspaces are destinations and always named; only zero-run
  // branches collapse into the bucket. The base checkout stays visible even
  // with no runs.
  const hasRuns = (b: TreeProjectBranch) => (b.sessions?.length ?? (b.session ? 1 : 0)) > 0;
  const namedIdle = idle.filter((b) => hasRuns(b) || b.main_checkout);
  const emptyIdle = idle.filter((b) => !hasRuns(b) && !b.main_checkout);
  return (
    <>
      <div
        className={`row${open ? " open" : ""}`}
        onContextMenu={
          p.onProjectMenu
            ? (e) => {
                e.preventDefault();
                p.onProjectMenu!(e.currentTarget, id);
              }
            : undefined
        }
      >
        <div
          className="row-main"
          role="button"
          tabIndex={0}
          aria-expanded={open}
          onClick={(e) => {
            // Pointer clicks outside the chevron were always inert; detail 0
            // is keyboard or assistive-tech activation.
            if (e.detail === 0) p.onToggleProject(id);
          }}
          onKeyDown={(e) => {
            if (e.target !== e.currentTarget || (e.key !== "Enter" && e.key !== " ")) return;
            e.preventDefault();
            p.onToggleProject(id);
          }}
        >
          <Twisty has onClick={() => p.onToggleProject(id)} />
          <span className="nm">
            {id}
            {pr.project.machine_id && p.mainMachineId && pr.project.machine_id !== p.mainMachineId ? (
              <span className="mtag">{pr.project.machine_name ?? pr.project.machine_id}</span>
            ) : null}
          </span>
        </div>
        <span className="rt">
          <IconButton
            icon="plus"
            size="hov"
            className="hov"
            label={`在 ${id} 启动 Agent`}
            onClick={() => p.onNew(id)}
          />
          {p.onProjectMenu ? (
            <IconButton
              icon="more"
              size="hov"
              className="hov"
              label="更多操作"
              onClick={(e) => p.onProjectMenu!(e.currentTarget, id)}
            />
          ) : null}
          {pr.open_asks ? <span className="n cnt">{pr.open_asks}</span> : null}
        </span>
      </div>
      {open
        ? [...live, ...namedIdle].map((b) => <WorkspaceBranchRow key={b.id} projectId={id} branch={b} {...p} />)
        : null}
      {emptyIdle.length ? (
        <>
          <TreeRow more ariaExpanded={!!p.openIdle[id]} onClick={() => p.onToggleIdle(id)}>
            空工作区 {emptyIdle.length} 个
          </TreeRow>
          {p.openIdle[id]
            ? emptyIdle.map((b) => <WorkspaceBranchRow key={b.id} projectId={id} branch={b} idle {...p} />)
            : null}
        </>
      ) : null}
    </>
  );
}

/** Aggregate state glyph for a branch's sessions. */
function branchGlyph(sessions: TreeAgentSession[]): Parameters<typeof StateGlyph>[0]["state"] {
  if (sessions.some((s) => s.status === "waiting")) return "wait";
  if (sessions.some((s) => s.status === "running")) return "run";
  if (sessions.some((s) => s.status === "failed")) return "err";
  if (sessions.some((s) => s.status === "done")) return "done";
  return "idle";
}

function BranchSessionRows({
  projectId,
  branch,
  sessions,
  ...p
}: SidebarProps & {
  projectId: string;
  branch: TreeProjectBranch;
  sessions: TreeAgentSession[];
}) {
  return (
    <>
      {sessions.map((s) => (
        <TreeRow
          key={s.id}
          sub
          className="ws-run"
          active={
            p.activeKey === workspaceKey(projectId, workspaceRouteBranch(branch)) &&
            (p.activeSessionId ? p.activeSessionId === s.id : branch.session?.id === s.id)
          }
          unread={shownUnread(p, s)}
          onClick={() => p.onOpenWorkspaceSession(projectId, workspaceRouteBranch(branch), s.id)}
          onMenu={readMenu(p, s)}
        >
          <StateGlyph state={s.status} />
          <span className="nm">{s.title}</span>
          <span className="rt">{s.time_label ?? ""}</span>
        </TreeRow>
      ))}
    </>
  );
}

/**
 * One branch workspace row. The branch is the container; its sessions unfold
 * as sub-rows. A branch with several sessions starts unfolded so the
 * multi-session model is visible; single-session branches keep the compact
 * worker line (the session itself is the "now" text).
 */
function WorkspaceBranchRow({
  projectId,
  branch,
  idle,
  ...p
}: SidebarProps & { projectId: string; branch: TreeProjectBranch; idle?: boolean }) {
  const sessions = branch.sessions?.length ? branch.sessions : branch.session ? [branch.session] : [];
  const [expanded, setExpanded] = useState(sessions.length > 1);
  const ref = workspaceRefOf(p.activeKey);
  const route = workspaceRouteBranch(branch);
  const active =
    (ref?.projectId === projectId && ref?.branch === route) ||
    p.activeKey === `s:${branch.session?.id ?? ""}`;
  const changes = branch.changes ?? branch.session?.changes;
  const liveCount = sessions.filter((s) => s.status === "running" || s.status === "waiting").length;
  const newest = sessions[0];
  const w = p.workerActor(newest?.worker);
  const multi = sessions.length > 1;
  const ownTerminal = !!newest?.own_terminal;
  // Single-session line: who is running it (or the terminal-owned label) then
  // one human state phrase — never the raw tool `now` command.
  // The workspace's title leads; its branch is the secondary mono text.
  const label = branch.main_checkout ? branch.live_branch || branch.name : branch.title || branch.name;
  const titled = !branch.main_checkout && label !== branch.name;
  const openMenu = (anchor: HTMLElement) => p.onWorkspaceMenu?.(anchor, projectId, branch);
  const singleWho = ownTerminal ? "由你在终端中启动" : (w?.name ?? newest?.worker ?? "");
  const singleState = newest?.state_text ?? "";
  const summary = idle
    ? branch.age_label ?? ""
    : multi
      ? `${sessions.length} 个对话${liveCount ? ` · ${liveCount} 个运行中` : ""}`
      : "";
  return (
    <>
      <TreeRow
        wt
        active={active}
        unread={sessions.some((s) => shownUnread(p, s))}
        ariaExpanded={sessions.length ? expanded : undefined}
        onClick={() => p.onGo(workspaceKey(projectId, route))}
        onContextMenu={
          p.onWorkspaceMenu
            ? (e) => {
                e.preventDefault();
                openMenu(e.currentTarget);
              }
            : undefined
        }
        onKeyDown={(e) => {
          if (!sessions.length || (e.key !== "ArrowRight" && e.key !== "ArrowLeft")) return;
          const next = e.key === "ArrowRight";
          if (expanded === next) return;
          e.preventDefault();
          setExpanded(next);
        }}
      >
        <Twisty has={sessions.length > 0} onClick={() => setExpanded((v) => !v)} />
        <StateGlyph state={branchGlyph(sessions)} />
        <span className="two">
          <span className={`br${titled ? " titled" : ""}`}>
            <span className="br-txt" title={branch.name}>{label}</span>
            {branch.main_checkout ? <span className="base-tag">本地</span> : null}
          </span>
          <span className="now">
            {titled ? <span className="br-name">{branch.name}</span> : null}
            {idle || multi ? (
              summary
            ) : (
              <>
                {!ownTerminal && w ? <Aic actor={w} size="xs" /> : null}
                {singleWho}
                {singleState ? `${WIDE_SPACE}${singleState}` : ""}
              </>
            )}
          </span>
        </span>
        <span className="rt">
          {p.onWorkspaceMenu ? (
            <span
              className="hov ws-more"
              aria-hidden="true"
              onClick={(e) => {
                e.stopPropagation();
                openMenu(e.currentTarget);
              }}
            >
              ⋯
            </span>
          ) : null}
          <DiffStat add={changes?.added ?? undefined} del={changes?.removed ?? undefined} />
        </span>
      </TreeRow>
      {expanded && sessions.length ? (
        <BranchSessionRows projectId={projectId} branch={branch} sessions={sessions} {...p} />
      ) : null}
    </>
  );
}
