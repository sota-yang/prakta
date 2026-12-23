import { useState, type ReactNode } from "react";
import { channelName, type ActorRef, type Agent, type Project, type Tree, type TreeProjectBranch } from "../api/types";
import {
  conversationRows,
  groupConversations,
  withNews,
  type ConversationGroup,
  type ConversationRow,
  type ListGrouping,
} from "../app/conversationList";
import { workspaceKey, workspaceRef, workspaceRouteBranch, workspaceTitle } from "../app/router";
import { Icon, type IconName } from "../icons";
import { Aic, LogoMark } from "./Avatar";
import { IconButton, Segmented } from "./controls";
import { ChangeCount } from "./ResultCard";
import { StateGlyph } from "./StateGlyph";

export type UiMode = "simple" | "pro";

export interface SidebarProps {
  tree: Tree;
  activeKey: string;
  /** The conversation on screen in a view that holds several. */
  activeSessionId?: string;
  mode: UiMode;
  grouping: ListGrouping;
  dark: boolean;
  mainMachineId?: string;
  workerActor: (id: string | null | undefined) => ActorRef | undefined;
  /** A conversation on screen is read as it changes: its row shows read. */
  onScreen?: (sessionId: string) => boolean;
  /** Only rows with news (pro). */
  newsOnly?: boolean;
  onGo: (key: string) => void;
  onOpen: (row: ConversationRow) => void;
  onNew: (projectId?: string) => void;
  onAddProject: () => void;
  onPalette: () => void;
  onMode: (mode: UiMode) => void;
  onGrouping: (grouping: ListGrouping) => void;
  onNewsOnly?: (on: boolean) => void;
  onToggleTheme: () => void;
  onCollapse?: () => void;
  /** Right-click and the hover ⋯ of a conversation, an assistant and a project. */
  onRowMenu?: (anchor: HTMLElement, row: ConversationRow) => void;
  onAgentMenu?: (anchor: HTMLElement, agentId: string) => void;
  onProjectMenu?: (anchor: HTMLElement, projectId: string) => void;
}

const modKey = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl ";
/** A long list shows this many rows of a group before 再显示. */
const GROUP_ROWS = 30;

export function agentActor(a: Agent): ActorRef {
  return { kind: "agent", id: a.id, name: a.name, color: a.color, icon: a.icon };
}

/** The left column: where to go, then every conversation as one list. Navigation is reported upward. */
export function Sidebar(p: SidebarProps) {
  const pro = p.mode === "pro";
  const grouping = pro ? p.grouping : "time";
  const all = conversationRows(p.tree, p.onScreen);
  const rows = pro && p.newsOnly ? withNews(all, p.onScreen) : all;
  const groups = groupConversations(rows, p.tree, grouping);
  return (
    <aside className={`side${pro ? " pro" : ""}`} id="side" aria-label="侧栏">
      <div className="brand">
        <LogoMark />
        <span>Prakta</span>
        <span className="sp" />
        {p.onCollapse ? <IconButton icon="side" label="收起侧栏" onClick={p.onCollapse} /> : null}
      </div>
      <nav className="nav">
        <NavItem icon="edit" label="新对话" hint={`${modKey}⇧O`} active={p.activeKey === "home"} onClick={() => p.onGo("home")} />
        <NavItem icon="search" label="搜索" hint={`${modKey}K`} onClick={p.onPalette} />
        <NavItem icon="assistants" label="助手" active={p.activeKey === "bots"} onClick={() => p.onGo("bots")} />
        <NavItem icon="plug" label="插件" active={p.activeKey === "plug"} onClick={() => p.onGo("plug")}>
          {p.tree.plugin_error ? <span className="alertdot" role="img" aria-label="有插件需要处理" /> : null}
        </NavItem>
      </nav>
      {pro ? (
        <div className="grouping">
          <Segmented
            wide
            label="分组方式"
            value={p.grouping}
            onChange={p.onGrouping}
            options={[
              { value: "time", label: "时间" },
              { value: "project", label: "项目" },
              { value: "assistant", label: "助手" },
            ]}
          />
          {p.onNewsOnly ? (
            <IconButton
              icon="filter"
              label="只看有更新的"
              active={!!p.newsOnly}
              aria-pressed={!!p.newsOnly}
              onClick={() => p.onNewsOnly!(!p.newsOnly)}
            />
          ) : null}
        </div>
      ) : null}
      <div className="convlist">
        {groups.map((g) => (
          <Group key={g.id} group={g} {...p} />
        ))}
        {grouping === "project" ? <OtherProjects projects={p.tree.quiet_projects ?? []} {...p} /> : null}
        {!all.length && !p.tree.projects.length ? (
          <p className="convnone">还没有对话。说说要做什么，第一个对话就会出现在这里。</p>
        ) : null}
      </div>
      <div className="sidefoot">
        <Segmented
          label="界面模式"
          value={p.mode}
          onChange={p.onMode}
          options={[
            { value: "simple", label: "普通" },
            { value: "pro", label: "专业" },
          ]}
        />
        <span className="sp" />
        <IconButton icon={p.dark ? "sun" : "moon"} label="切换深浅色" onClick={p.onToggleTheme} />
        <IconButton icon="sliders" label="设置" active={p.activeKey === "set"} onClick={() => p.onGo("set")} />
      </div>
    </aside>
  );
}

function NavItem({
  icon,
  label,
  hint,
  active,
  onClick,
  children,
}: {
  icon: IconName;
  label: string;
  hint?: string;
  active?: boolean;
  onClick: () => void;
  children?: ReactNode;
}) {
  return (
    <button type="button" className="navitem" aria-current={active ? "page" : undefined} onClick={onClick}>
      <Icon name={icon} />
      <span>{label}</span>
      {children}
      {hint ? <span className="kbd" aria-hidden="true">{hint}</span> : null}
    </button>
  );
}

function Group({ group: g, ...p }: SidebarProps & { group: ConversationGroup }) {
  const [open, setOpen] = useState(!g.folded);
  const [shown, setShown] = useState(GROUP_ROWS);
  const [emptyOpen, setEmptyOpen] = useState(false);
  const rows = open ? g.rows.slice(0, shown) : [];
  const worker = g.workerId ? p.workerActor(g.workerId) : undefined;
  const actor = g.agent ? agentActor(g.agent) : worker;
  const project = g.projectId ? p.tree.projects.find((x) => x.project.id === g.projectId)?.project : undefined;
  const machine =
    project?.machine_id && p.mainMachineId && project.machine_id !== p.mainMachineId
      ? (project.machine_name ?? project.machine_id)
      : undefined;
  const menu =
    g.agent && p.onAgentMenu
      ? (el: HTMLElement) => p.onAgentMenu!(el, g.agent!.id)
      : g.projectId && p.onProjectMenu
        ? (el: HTMLElement) => p.onProjectMenu!(el, g.projectId!)
        : undefined;
  const label = (
    <>
      {g.projectId ? <Icon name="folder" /> : actor ? <Aic actor={actor} size="xs" /> : null}
      <span className="el">{worker?.name ?? g.label}</span>
      {g.folded ? <span className="n">{g.rows.length}</span> : null}
      {machine ? <span className="machine">{machine}</span> : null}
    </>
  );
  return (
    <section
      className={`convgroup${g.needsYou ? " needs" : ""}`}
      aria-label={worker?.name ?? g.label}
    >
      <div
        className="convhead"
        onContextMenu={
          menu
            ? (e) => {
                e.preventDefault();
                menu(e.currentTarget);
              }
            : undefined
        }
      >
        {g.folded ? (
          <button type="button" className={`foldhead${open ? " open" : ""}`} aria-expanded={open} onClick={() => setOpen(!open)}>
            <Icon name="chev" />
            {label}
          </button>
        ) : (
          label
        )}
        <span className="sp" />
        {g.projectId ? (
          <IconButton icon="plus" size="sec" className="onhover" label={`在 ${g.projectId} 新建对话`} onClick={() => p.onNew(g.projectId)} />
        ) : null}
        {menu ? (
          <IconButton icon="more" size="sec" className="onhover" label={`${g.label} 的更多操作`} onClick={(e) => menu(e.currentTarget)} />
        ) : null}
      </div>
      {rows.map((r) => (
        <Row key={r.id} row={r} group={g} {...p} />
      ))}
      {open && g.rows.length > shown ? (
        <button type="button" className="convmore" onClick={() => setShown((n) => n + GROUP_ROWS)}>
          再显示 {Math.min(GROUP_ROWS, g.rows.length - shown)} 个
        </button>
      ) : null}
      {g.emptyWorkspaces?.length ? (
        <>
          <button type="button" className="convmore" aria-expanded={emptyOpen} onClick={() => setEmptyOpen(!emptyOpen)}>
            空分支 {g.emptyWorkspaces.length} 个
          </button>
          {emptyOpen
            ? g.emptyWorkspaces.map((b) => <EmptyBranch key={b.id} projectId={g.projectId!} branch={b} {...p} />)
            : null}
        </>
      ) : null}
    </section>
  );
}

function isActive(r: ConversationRow, p: Pick<SidebarProps, "activeKey" | "activeSessionId">): boolean {
  if (r.workspace) {
    const at = workspaceRef(p.activeKey);
    const here = at ? workspaceKey(at.projectId, at.branch) === r.key : r.workspace.sessions.some((s) => p.activeKey === `s:${s.id}`);
    return here && (!r.sessionId || !p.activeSessionId || r.sessionId === p.activeSessionId);
  }
  return p.activeKey === r.key;
}

function Row({ row: r, group, ...p }: SidebarProps & { row: ConversationRow; group: ConversationGroup }) {
  const actor = r.agent ? agentActor(r.agent) : (p.workerActor(r.session.worker) ?? { kind: "worker" as const, id: r.session.worker ?? "", name: "" });
  const active = isActive(r, p);
  const menu = p.onRowMenu;
  return (
    <div
      className={`conv${r.unread ? " unread" : ""}`}
      onContextMenu={
        menu
          ? (e) => {
              e.preventDefault();
              menu(e.currentTarget, r);
            }
          : undefined
      }
    >
      <button
        type="button"
        className="convmain"
        title={r.title}
        aria-current={active ? "page" : undefined}
        aria-description={r.unread ? "未读" : undefined}
        onClick={() => p.onOpen(r)}
      >
        <Aic actor={actor} />
        <span className="convbody">
          <span className="convtitle el">{r.kind === "main" && group.agent ? "主对话" : r.title}</span>
          {p.mode === "pro" ? <Detail row={r} group={group} /> : null}
        </span>
        {r.status === "waiting" || r.status === "running" || r.status === "failed" ? (
          <StateGlyph state={r.status} />
        ) : r.unread ? (
          <span className="unreaddot" />
        ) : null}
      </button>
      {menu ? (
        <IconButton icon="more" size="sec" className="onhover" label={`${r.title} 的更多操作`} onClick={(e) => menu(e.currentTarget, r)} />
      ) : null}
    </div>
  );
}

/** The second line of a row in pro mode: where the work is, or whose chat it is. */
function Detail({ row: r, group }: { row: ConversationRow; group: ConversationGroup }) {
  const w = r.workspace;
  if (w) {
    const changes = w.branch.changes ?? r.session.changes;
    const branch = w.branch.main_checkout
      ? w.branch.live_branch || w.branch.name
      : workspaceTitle(workspaceRouteBranch(w.branch));
    return (
      <span className="convdetail">
        <span className="el mono">
          {group.projectId ? "" : `${w.projectId} / `}
          {branch}
        </span>
        {w.branch.main_checkout ? <span>本地</span> : null}
        {w.sessions.length > 1 ? <span>{w.sessions.length} 个对话</span> : null}
        <span className="stat">
          <ChangeCount changes={changes} />
        </span>
      </span>
    );
  }
  const channel = channelName(r.session.channel);
  const parts = [
    group.agent || r.kind === "main" ? undefined : r.agent?.name,
    r.kind === "main" ? "主对话" : r.kind === "scheduled" ? "定时" : channel,
  ].filter(Boolean);
  return (
    <span className="convdetail">
      <span className="el">{parts.join(" · ")}</span>
      <span className="stat">{r.session.time_label ?? ""}</span>
    </span>
  );
}

function EmptyBranch({ projectId, branch, ...p }: SidebarProps & { projectId: string; branch: TreeProjectBranch }) {
  const key = workspaceKey(projectId, workspaceRouteBranch(branch));
  return (
    <div className="conv">
      <button type="button" className="convmain" aria-current={p.activeKey === key ? "page" : undefined} onClick={() => p.onGo(key)}>
        <Icon name="branch" />
        <span className="convbody">
          <span className="convtitle el mono">{branch.main_checkout ? branch.live_branch || branch.name : branch.name}</span>
        </span>
        {branch.main_checkout ? <span className="machine">本地</span> : null}
      </button>
    </div>
  );
}

/** Projects without recent work, and the way to add one. */
function OtherProjects({ projects, ...p }: SidebarProps & { projects: Project[] }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="convgroup" aria-label="其他项目">
      {projects.length ? (
        <button type="button" className="convmore" aria-expanded={open} onClick={() => setOpen(!open)}>
          其他项目 {projects.length} 个
        </button>
      ) : null}
      {open
        ? projects.map((q) => (
            <div
              key={q.id}
              className="conv"
              onContextMenu={
                p.onProjectMenu
                  ? (e) => {
                      e.preventDefault();
                      p.onProjectMenu!(e.currentTarget, q.id);
                    }
                  : undefined
              }
            >
              <button type="button" className="convmain" onClick={() => p.onNew(q.id)}>
                <Icon name="folder" />
                <span className="convbody">
                  <span className="convtitle el">{q.id}</span>
                </span>
                <span className="machine">{q.last_active_display ?? ""}</span>
              </button>
            </div>
          ))
        : null}
      <button type="button" className="convmore" onClick={p.onAddProject}>
        添加项目
      </button>
    </section>
  );
}
