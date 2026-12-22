import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLiveTopics } from "../api/LiveProvider";
import { ApiError } from "../api/client";
import {
  fetchAsk,
  useAnswerAsk,
  useAppearanceSettings,
  useSaveAppearance,
  useSaveAskDraft,
  useSaveBranchFileContent,
  useWriteAgentFile,
  useSearch,
  useTree,
  useWorkers,
} from "../api/queries";
import { answerText, isWorkerSession, type AgentFile, type Ask, type Session } from "../api/types";
import { AppFrame, SplitHeader, initialPane, type PaneState } from "../components/AppFrame";
import type { TabDrag } from "./tabDrag";
import { Aic } from "../components/Avatar";
import { useMenu } from "../components/Menu";
import { Palette, type PaletteItem } from "../components/Palette";
import { QuickOpen } from "../components/QuickOpen";
import { Sidebar, agentActor } from "../components/Sidebar";
import { StateGlyph } from "../components/StateGlyph";
import type { DisclosureState } from "../components/Timeline";
import { useWorkspaceActions } from "../components/WorkspaceHeader";
import { useSidebarMenus } from "./sidebarMenus";
import { LiveIndicator } from "../components/LiveIndicator";
import { Toast } from "../components/Toast";
import { paneCoexistsWithSplit, shouldAutoOpenPane, splitAllowed } from "../components/panePolicy";
import { useMemorySet } from "../hooks/useMemorySet";
import { useStoredFlag } from "../hooks/useStoredFlag";
import { useBreakpoints } from "../hooks/useWidth";
import { Icon } from "../icons";
import { SessionScreen } from "../views/SessionScreen";
import { RightPane, type PaneTarget } from "../views/RightPane";
import type { GoneAnswer } from "../views/OverviewView";
import { DraftStore } from "./drafts";
import { DirtyFileDialog } from "./DirtyFileDialog";
import { clearFileDraft, readFileBase, readFileDraft } from "./fileDrafts";
import { useSessionLookup, useMachinesInfo, useWorkerActor } from "./lookups";
import {
  findWorkspaceRow,
  hashFor,
  isGoneWorkspace,
  parseHash,
  workspaceKey,
  workspaceRef,
  workspaceRefOf,
  workspaceRouteBranch,
  workspaceTitle,
  type ViewKey,
} from "./router";
import { routeFor } from "./routes";
import { searchTarget, targetId, type SearchTarget } from "./searchHits";
import { ShellContext, type PaneTabId, type Shell as ShellApi } from "./shellContext";
import { useNotifications } from "./useNotifications";
import { useReadState } from "./useReadState";
import { useQueryClient } from "@tanstack/react-query";
import { qk } from "../api/liveCache";
import { fingerprint } from "../components/FileEditor";

export type Theme = "light" | "dark";
export type ThemePref = Theme | "auto";

const THEME_KEY = "prakta-theme";
const TABS_KEY = "prakta-tabs";
const DARK_QUERY = "(prefers-color-scheme: dark)";

/** Open tabs and the active one from the last session, keeping only keys a route can render. */
function savedTabs(): { tabs: ViewKey[]; active?: ViewKey } {
  try {
    const raw = typeof localStorage !== "undefined" ? localStorage.getItem(TABS_KEY) : null;
    const parsed = raw ? (JSON.parse(raw) as { tabs?: unknown; active?: unknown }) : null;
    const list = Array.isArray(parsed?.tabs) ? parsed.tabs.filter((k): k is string => typeof k === "string") : [];
    const tabs = list.filter((k) => k === "home" || routeFor(k) !== undefined);
    const active = typeof parsed?.active === "string" && tabs.includes(parsed.active) ? parsed.active : undefined;
    return { tabs, active };
  } catch {
    return { tabs: [] };
  }
}

function systemTheme(): Theme {
  return window.matchMedia?.(DARK_QUERY).matches ? "dark" : "light";
}

/** The owner's choice before the server's answer arrives: `?theme=`, else the last one seen here. */
export function initialThemePref(params: URLSearchParams): ThemePref {
  const p = params.get("theme");
  if (p === "dark" || p === "light") return p;
  const saved = typeof localStorage !== "undefined" ? localStorage.getItem(THEME_KEY) : null;
  return saved === "dark" || saved === "light" || saved === "auto" ? saved : "auto";
}

export function initialTheme(params: URLSearchParams): Theme {
  const pref = initialThemePref(params);
  return pref === "auto" ? systemTheme() : pref;
}


/**
 * The signed-in shell: tree, centre tabs with an optional split, and the right
 * pane following the focused session. The URL hash names the active tab and
 * carries one-shot deep-link state (`?pane=files&split=w502&menu=model`).
 */
export function Shell() {
  const first = useMemo(() => parseHash(window.location.hash), []);
  const bp = useBreakpoints();
  const width = bp.width;
  const mobile = bp.isMobile;
  const qc = useQueryClient();
  const { data: tree } = useTree();
  useLiveTopics(["tree", "asks", "sessions"]);
  const lookup = useSessionLookup();
  const workerActor = useWorkerActor();
  const machines = useMachinesInfo();
  const answerMut = useAnswerAsk();
  const draftMut = useSaveAskDraft();
  const saveBranchFile = useSaveBranchFileContent();
  const writeAgentFile = useWriteAgentFile();
  const menu = useMenu();

  const [themePref, setThemePref] = useState<ThemePref>(() => initialThemePref(first.params));
  const [system, setSystem] = useState<Theme>(systemTheme);
  const theme: Theme = themePref === "auto" ? system : themePref;
  const appearance = useAppearanceSettings();
  const saveAppearance = useSaveAppearance();
  // The server's appearance setting is the owner's choice; it wins once it
  // arrives unless the link pins a theme (adjusted during render, once).
  const [serverThemeApplied, setServerThemeApplied] = useState(false);
  const serverTheme = appearance.data?.theme;
  if (!serverThemeApplied && serverTheme) {
    setServerThemeApplied(true);
    if (!first.params.get("theme")) setThemePref(serverTheme);
  }
  const restored = useMemo(() => savedTabs(), []);
  const explicitTabs = (first.params.get("tabs") ?? "").split(",").filter(Boolean);
  const restorable = !explicitTabs.length;
  const [tabs, setTabs] = useState<ViewKey[]>(() => {
    // An explicit `?tabs=` link wins; otherwise reopen what the last visit left.
    const extra = explicitTabs;
    return [...new Set(["home", ...(restorable ? restored.tabs : []), ...extra, first.key])];
  });
  // A bare `#/` (or a hash naming a restored tab) reopens the last active tab;
  // any other deep link stays authoritative.
  const [active, setActive] = useState<ViewKey>(() =>
    restorable && first.key === "home" && restored.active ? restored.active : first.key,
  );
  useEffect(() => {
    try {
      localStorage.setItem(TABS_KEY, JSON.stringify({ tabs, active }));
    } catch {
      // storage unavailable: nothing to restore next time
    }
  }, [tabs, active]);
  const [params, setParams] = useState<URLSearchParams>(first.params);
  const historyMode = useRef<"push" | "replace">("replace");
  const overlayGuard = useRef(false);
  const overlayPopped = useRef(false);
  // VSCode-style preview tab: a single file tab replaced by the next single-click open.
  const [previewKey, setPreviewKey] = useState<ViewKey | null>(null);
  const [dirtyKeys, setDirtyKeys] = useState<Record<string, boolean>>({});
  const [pendingClose, setPendingClose] = useState<ViewKey | null>(null);
  const [closeError, setCloseError] = useState<string | null>(null);
  const [quickOpen, setQuickOpen] = useState(false);
  const quickRefRef = useRef<{ projectId: string; branch: string } | null>(null);
  const [splitId, setSplitId] = useState<string | null>(null);
  const [parked, setParked] = useState<ViewKey[]>([]);
  const [draggingTab, setDraggingTab] = useState<TabDrag | null>(null);
  const [pane, setPane] = useState<PaneState>(initialPane);
  const [sideOpen, setSideOpen] = useState(first.params.get("side") === "1");
  const [palette, setPalette] = useState<string | null>(first.params.get("palette"));
  const [drafts] = useState(() => new DraftStore());
  const [gone, setGone] = useState<GoneAnswer[]>([]);
  const [toast, setToast] = useState<{ text: string; n: number } | null>(null);
  const treeMode = first.params.get("tree");
  // Tree rows start open (agents, projects) like the prototype; `?tree=none|all` overrides.
  const [agentToggles, setAgentToggles] = useState<Record<string, boolean>>({});
  const [projectToggles, setProjectToggles] = useState<Record<string, boolean>>({});
  const [idleToggles, setIdleToggles] = useState<Record<string, boolean>>({});
  const [quietOpen, setQuietOpen] = useState(treeMode === "all");
  const withDefault = (toggles: Record<string, boolean>, ids: string[], dflt: boolean) =>
    Object.fromEntries(ids.map((id) => [id, toggles[id] ?? dflt]));
  const agentIds = tree?.agents.map((a) => a.agent.id) ?? [];
  const projectIds = tree?.projects.map((p) => p.project.id) ?? [];
  const openAgents = withDefault(agentToggles, agentIds, treeMode !== "none");
  const openProjects = withDefault(projectToggles, projectIds, treeMode !== "none");
  const openIdle = withDefault(idleToggles, projectIds, treeMode === "all");

  const opened = useMemorySet();
  const disclosure: DisclosureState = useMemo(
    () => ({
      // Like Orca: every work block starts as a one-line status, live or
      // finished; only an explicit open reveals its steps.
      isOpen: (key) => opened.has(key),
      toggle: (key, open) => {
        if (open) opened.add(key);
        else opened.remove(key);
      },
    }),
    [opened],
  );

  const toastFn = useCallback((text: string) => setToast((t) => ({ text, n: (t?.n ?? 0) + 1 })), []);

  const sessionOf = useCallback(
    (id: string | null | undefined): Session | undefined =>
      id ? (qc.getQueryData<Session>(qk.session(id)) ?? lookup(id)) : undefined,
    [qc, lookup],
  );

  /** The live worker session id a `w:<project>:<branch>` key names, from the tree.
   *  Prefer a running/waiting session (matches the workspace switcher), else newest. */
  const workspaceSessionId = useCallback(
    (key: ViewKey): string | undefined => {
      const ref = workspaceRef(key);
      if (!ref || !tree) return undefined;
      const branches = tree.projects.find((p) => p.project.id === ref.projectId)?.branches ?? [];
      const row = findWorkspaceRow(branches, ref.branch);
      const sessions = row?.sessions?.length ? row.sessions : row?.session ? [row.session] : [];
      return sessions.find((s) => s.status === "running" || s.status === "waiting")?.id ?? sessions[0]?.id;
    },
    [tree],
  );

  /** The full session record behind a `w:` key (tree id resolved through the cache). */
  const branchSessionOf = useCallback(
    (key: ViewKey): Session | undefined => sessionOf(workspaceSessionId(key)),
    [sessionOf, workspaceSessionId],
  );

  /** Pane policy on navigation (prototype `openTab`). */
  const autoPane = useCallback(
    (key: ViewKey, p: URLSearchParams) => {
      const paneSession = (k: ViewKey): Session | undefined => {
        const kind = k.split(":")[0];
        if (kind === "s") return sessionOf(k.slice(2));
        if (kind === "w") return branchSessionOf(k);
        if (kind === "diff" || kind === "file") return sessionOf(k.split(":")[1]);
        return undefined;
      };
      const explicit = p.get("pane");
      if (explicit === "0") {
        setPane((x) => ({ ...x, open: false, ctx: null }));
        return;
      }
      const wsRef = workspaceRefOf(key);
      if (explicit) {
        if (explicit === "afiles") {
          // `agent` names a Bot other than the one the tab is about (编辑 Bot
          // talks to the assistant beside the edited Bot's files).
          const agentId =
            p.get("agent") ??
            (key.startsWith("doc:") ? key.split(":")[1] : key.startsWith("s:") ? paneSession(key)?.actor.id : undefined);
          setPane((x) => ({
            ...x,
            open: true,
            sticky: true,
            tab: explicit,
            ctx: agentId ? { kind: "agent", agentId } : null,
          }));
          return;
        }
        if (wsRef) {
          const sid = p.get("session") ?? branchSessionOf(workspaceKey(wsRef.projectId, wsRef.branch))?.id;
          setPane((x) => ({
            ...x,
            open: true,
            sticky: true,
            tab: explicit === "diff" ? "changes" : explicit,
            ctx: { kind: "ws", projectId: wsRef.projectId, branch: wsRef.branch, sessionId: sid },
          }));
          return;
        }
        // Session, workspace, diff and file tabs all name the session the pane is about.
        const s = paneSession(key);
        setPane((x) => ({
          ...x,
          open: true,
          sticky: true,
          tab: explicit,
          ctx: !s ? null : isWorkerSession(s) ? { kind: "wt", sessionId: s.id } : { kind: "agent", agentId: s.actor.id },
        }));
        return;
      }
      if (key.startsWith("doc:")) {
        const agentId = key.split(":")[1];
        if (agentId) {
          setPane((x) => ({ ...x, open: width >= 1180 ? true : x.open, sticky: true, tab: "afiles", ctx: { kind: "agent", agentId } }));
        }
        return;
      }
      if (wsRef) {
        const wsKey = workspaceKey(wsRef.projectId, wsRef.branch);
        const s = branchSessionOf(wsKey);
        setPane((x) => {
          const open = shouldAutoOpenPane({
            isWorker: !!s && isWorkerSession(s),
            width,
            noAuto: x.noAuto,
            sticky: x.sticky,
          });
          // A just-started worker may not be in the tree yet; inherit the id
          // from the explicit wt ctx so browser/plugin panels bind immediately.
          const inheritedSid = x.ctx && x.ctx.kind === "wt" ? x.ctx.sessionId : undefined;
          const ctx = {
            kind: "ws" as const,
            projectId: wsRef.projectId,
            branch: wsRef.branch,
            sessionId: p.get("session") ?? s?.id ?? inheritedSid,
          };
          // A sticky pane the owner opened by hand stays and follows the workspace.
          if (x.sticky && x.open) return { ...x, ctx };
          if (!open) return { ...x, open: false, ctx: null, sticky: false };
          return { ...x, open: true, ctx, tab: x.tab === "afiles" ? "changes" : x.tab || "changes" };
        });
        return;
      }
      if (!key.startsWith("s:")) {
        // Home, new, settings, plugins, usage and trace show no session: the pane closes (prototype `openTab`).
        if (!/^(diff|file|p):/.test(key)) {
          setPane((x) => ({ ...x, open: false, ctx: null, sticky: false }));
        }
        return;
      }
      const s = paneSession(key);
      setPane((x) => {
        if (!s) {
          // No session record yet (e.g. a just-started worker): keep an
          // explicit ctx instead of closing the follow-mode pane.
          return x;
        }
        const worker = isWorkerSession(s);
        const open = shouldAutoOpenPane({
          isWorker: worker,
          width,
          noAuto: x.noAuto,
          sticky: x.sticky,
        });
        if (worker) {
          if (open) return { ...x, open: true, ctx: null, tab: "diff" };
          // A pane the owner opened by hand stays and follows the focused session.
          return x.sticky && x.open ? { ...x, ctx: null } : { ...x, open: false, ctx: null };
        }
        return open ? x : { ...x, open: false, ctx: null };
      });
    },
    [sessionOf, branchSessionOf, width],
  );

  const go = useCallback(
    (
      key: ViewKey,
      p: URLSearchParams = new URLSearchParams(),
      opts: { preview?: boolean; pin?: boolean; history?: "push" | "replace" } = {},
    ) => {
      historyMode.current = opts.history ?? "push";
      const closesMobileOverlay =
        sideOpen || (pane.open && width <= 820 && /^(wf|wd):/.test(key));
      if (closesMobileOverlay && overlayGuard.current) {
        // Replace the transient Back entry with the destination instead of
        // later popping back to the underlying session.
        historyMode.current = "replace";
        overlayGuard.current = false;
      }
      const keyOpen = tabs.includes(key);
      // A single-click file open replaces the current preview tab unless that
      // preview is dirty (unsaved work pins it) or the target is already open.
      const replacePreview =
        !!opts.preview &&
        !!previewKey &&
        previewKey !== key &&
        tabs.includes(previewKey) &&
        !dirtyKeys[previewKey] &&
        !keyOpen;
      if (replacePreview && previewKey) {
        setTabs((t) => t.map((k) => (k === previewKey ? key : k)));
        setPreviewKey(key);
        clearFileDraft(drafts, previewKey);
      } else if (!keyOpen) {
        setTabs((t) => [...t, key]);
        if (opts.preview) setPreviewKey(key);
      }
      // An already-open tab is just activated; do not re-mark it as preview.
      if (opts.pin) setPreviewKey((pk) => (pk === key ? null : pk));
      setActive(key);
      setParams(p);
      setSideOpen(false);
      setSplitId(p.get("split"));
      setGone([]);
      autoPane(key, p);
      // On a phone the right pane is a full-screen sheet; opening a file or
      // diff must dismiss it so the new centre tab is actually visible.
      if (width <= 820 && /^(wf|wd):/.test(key)) {
        setPane((x) => ({ ...x, open: false }));
      }
    },
    [autoPane, previewKey, dirtyKeys, tabs, drafts, width, sideOpen, pane.open],
  );

  const setTabDirty = useCallback((key: ViewKey, dirty: boolean) => {
    setDirtyKeys((m) => (m[key] === dirty ? m : { ...m, [key]: dirty }));
    // Editing a preview promotes it to a pinned tab.
    if (dirty) setPreviewKey((pk) => (pk === key ? null : pk));
  }, []);

  const pinTab = useCallback((key: ViewKey) => {
    setPreviewKey((pk) => (pk === key ? null : pk));
  }, []);

  // Deep link: apply pane/split policy once the linked session is known
  // (state adjusted during render, guarded to run once).
  const [firstApplied, setFirstApplied] = useState(false);
  const firstW = workspaceRef(first.key);
  const firstWSid = firstW ? workspaceSessionId(first.key) : undefined;
  const firstSid = /^(s|diff|file):/.test(first.key) ? first.key.split(":")[1] : firstWSid;
  const firstSession = firstSid ? sessionOf(firstSid) : undefined;
  // A workspace with no live session is valid on its own (empty state); wait
  // only for the tree, otherwise for the linked session like the `s:` route.
  const firstReady = firstW ? !!tree && (!firstWSid || !!firstSession) : !firstSid || (!!firstSession && !!tree);
  if (!firstApplied && firstReady) {
    setFirstApplied(true);
    autoPane(first.key, first.params);
    const sp = first.params.get("split");
    if (sp) setSplitId(sp);
  }

  // Hash <-> active tab. Compare the full canonical hash so adding a query
  // param on the same key (e.g. `?session=` while switching workspace sessions)
  // is still written.
  useEffect(() => {
    const want = hashFor(active, params);
    if (window.location.hash !== want) {
      if (historyMode.current === "push") window.history.pushState(null, "", want);
      else window.history.replaceState(null, "", want);
    }
    historyMode.current = "replace";
  }, [active, params]);
  useEffect(() => {
    const onHash = () => {
      const loc = parseHash(window.location.hash);
      go(loc.key, loc.params);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [go]);

  const openAskCount = tree?.open_ask_count ?? 0;
  useEffect(() => {
    document.title = openAskCount ? `(${openAskCount}) Prakta` : "Prakta";
  }, [openAskCount]);

  useEffect(() => {
    localStorage.setItem(THEME_KEY, themePref);
  }, [themePref]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => {
    const mq = window.matchMedia?.(DARK_QUERY);
    if (!mq?.addEventListener) return;
    const onChange = () => setSystem(mq.matches ? "dark" : "light");
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const saveTheme = saveAppearance.mutate;
  const chooseTheme = useCallback(
    (t: ThemePref) => {
      setThemePref(t);
      saveTheme({ theme: t }, { onError: () => toastFn("外观设置保存失败") });
    },
    [saveTheme, toastFn],
  );
  const toggleTheme = useCallback(() => chooseTheme(theme === "light" ? "dark" : "light"), [chooseTheme, theme]);

  // Global keys: ⌘⇧O / Ctrl+Shift+O opens 新建对话; ⌘K / Ctrl K toggles the palette;
  // Ctrl/Cmd+P quick-opens files; Esc closes overlays/split.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.shiftKey && e.key.toLowerCase() === "o") {
        e.preventDefault();
        go("new");
      } else if (mod && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => (p === null ? "" : null));
      } else if (mod && e.key.toLowerCase() === "p") {
        e.preventDefault();
        // Only open when a workspace tree is in scope; otherwise there is nothing to search.
        if (quickRefRef.current) setQuickOpen((v) => !v);
      } else if (e.key === "Escape") {
        setQuickOpen(false);
        if (palette === null && splitId) setSplitId(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, palette, splitId]);

  const closeTabNow = useCallback(
    (key: ViewKey) => {
      if (key === "home") return;
      setTabs((t) => {
        const i = t.indexOf(key);
        if (i < 0) return t;
        const next = t.filter((x) => x !== key);
        setActive((a) => (a === key ? (next[Math.min(i, next.length - 1)] ?? "home") : a));
        return next;
      });
      setPreviewKey((pk) => (pk === key ? null : pk));
      setDirtyKeys((m) => {
        if (!(key in m)) return m;
        const next = { ...m };
        delete next[key];
        return next;
      });
      clearFileDraft(drafts, key);
      setPendingClose((p) => (p === key ? null : p));
      setCloseError(null);
    },
    [drafts],
  );

  const closeTab = useCallback(
    (key: ViewKey) => {
      if (key === "home") return;
      if (dirtyKeys[key]) {
        setCloseError(null);
        setPendingClose(key);
        return;
      }
      closeTabNow(key);
    },
    [closeTabNow, dirtyKeys],
  );

  const saveAndClose = useCallback(async () => {
    if (!pendingClose || saveBranchFile.isPending || writeAgentFile.isPending) return;
    const ref = workspaceRefOf(pendingClose);
    const content = readFileDraft(drafts, pendingClose);
    const doc = agentDocRef(pendingClose);
    if (doc && content !== null) {
      const base = readFileBase(drafts, pendingClose);
      const now = qc.getQueryData<AgentFile>(qk.agentFile(doc.agentId, doc.fileId));
      const current = now ? (now.content ?? now.body_md ?? "") : null;
      if (base && current !== null && base !== fingerprint(current)) {
        setCloseError("文件在你编辑期间被修改过，请取消后在标签里重新载入或覆盖。");
        return;
      }
      try {
        await writeAgentFile.mutateAsync({ ...doc, content });
        closeTabNow(pendingClose);
      } catch (e) {
        setCloseError(e instanceof ApiError ? `保存失败：${e.message}` : "保存失败，请取消后在文件中检查后再保存。");
      }
      return;
    }
    if (ref?.kind !== "wf" || !ref.path || content === null) {
      setCloseError("找不到这个文件的编辑内容；请取消后重新打开并保存。");
      return;
    }
    try {
      await saveBranchFile.mutateAsync({
        project: ref.projectId,
        branch: ref.branch,
        path: ref.path,
        content,
        baseSha: readFileBase(drafts, pendingClose),
      });
      closeTabNow(pendingClose);
    } catch {
      setCloseError("保存失败（可能有外部修改），请取消后在文件中检查冲突再保存或放弃。");
    }
  }, [closeTabNow, drafts, pendingClose, qc, saveBranchFile, writeAgentFile]);

  useEffect(() => {
    if (!Object.values(dirtyKeys).some(Boolean)) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirtyKeys]);

  const openSession = useCallback((id: string) => go(`s:${id}`), [go]);

  const split = useCallback(
    (id: string) => {
      if (!splitAllowed(width)) {
        openSession(id);
        return;
      }
      setSplitId(id);
      const s = sessionOf(id);
      if (paneCoexistsWithSplit(width)) {
        if (s && isWorkerSession(s)) setPane((x) => ({ ...x, open: true, ctx: null, tab: "diff" }));
      } else {
        setPane((x) => ({ ...x, open: false, ctx: null }));
      }
    },
    [width, openSession, sessionOf],
  );

  const answer = useCallback(
    (askId: string, index: number, text?: string): Promise<void> => {
      const ask =
        qc.getQueryData<Ask>(qk.ask(askId)) ??
        qc.getQueryData<{ open_asks: Ask[] }>(qk.overview)?.open_asks.find((a) => a.id === askId);
      if (ask && ask.state !== "open") return Promise.resolve();
      const body = index >= 0 ? { option_index: index } : { text: text ?? "" };
      return answerMut
        .mutateAsync({ askId, answer: body })
        .then((r) => {
          if (active === "home") {
            setGone((g) => [...g, { id: askId, title: r.ask.title ?? r.ask.question, answer: answerText(r.ask) }]);
          }
        })
        .catch((e) => {
          toastFn("回答失败，请重试");
          throw e;
        });
    },
    [qc, answerMut, active, toastFn],
  );

  const saveDraft = draftMut.mutate;
  // One object while nothing it holds changes: every view reads it from context.
  const shellApi: ShellApi = useMemo(
    () => ({
      width,
      mobile,
      go: (k, p, opts) => go(k, p, opts),
      closeTab,
      setTabDirty,
      pinTab,
      themePref,
      setTheme: chooseTheme,
      openSession,
      split,
      openWorkerPane: (sessionId, tab = "diff") =>
        setPane((x) => ({ ...x, open: true, sticky: true, ctx: { kind: "wt", sessionId }, tab })),
      openWorkspacePane: (projectId, branch, tab = "changes") =>
        setPane((x) => ({
          ...x,
          open: true,
          sticky: true,
          ctx: { kind: "ws", projectId, branch },
          tab: tab === "diff" ? "changes" : tab,
        })),
      openAgentPane: (agentId, tab = "afiles") =>
        setPane((x) => ({ ...x, open: true, sticky: true, ctx: { kind: "agent", agentId }, tab })),
      showQuietProjects: () => setQuietOpen(true),
      answer,
      saveAskDraft: (askId, draft) => void saveDraft({ askId, draft }),
      toast: toastFn,
      menu: menu.open,
      drafts,
      disclosure,
      params,
    }),
    [width, mobile, go, closeTab, setTabDirty, pinTab, themePref, chooseTheme, openSession, split, answer, saveDraft, toastFn, menu.open, drafts, disclosure, params],
  );
  const workspaceActions = useWorkspaceActions(shellApi);
  const treeAgents = useMemo(() => tree?.agents.map((a) => a.agent) ?? [], [tree]);
  const sidebarMenus = useSidebarMenus(shellApi, treeAgents);

  // Deep-link menus on a session (`?menu=model|color|amodel`).
  const menuParam = params.get("menu");
  useEffect(() => {
    if (!menuParam || !active.startsWith("s:")) return;
    const sel =
      menuParam === "model" ? ".comp .no-m .pick" : menuParam === "color" ? ".rctx .avb" : menuParam === "amodel" ? ".rctx .pick" : null;
    if (!sel) return;
    const t = window.setTimeout(() => document.querySelector<HTMLElement>(sel)?.click(), 300);
    return () => window.clearTimeout(t);
  }, [menuParam, active]);

  const activeSession = active.startsWith("s:")
    ? sessionOf(active.slice(2))
    : active.startsWith("w:")
      ? branchSessionOf(active)
      : undefined;
  const splitSession = splitId ? sessionOf(splitId) : undefined;
  const shownId = active.startsWith("s:") ? active.slice(2) : active.startsWith("w:") ? (params.get("session") ?? workspaceSessionId(active)) : undefined;
  const readState = useReadState([shownId, splitSession?.id], () => toastFn("标记失败，请重试"));
  useNotifications(go);
  const [activeOnly, setActiveOnly] = useStoredFlag("prakta-tree-active", false);

  const activeWorkspaceRef = workspaceRefOf(active);
  const activeWorkspaceSessionId =
    params.get("session") ??
    (activeWorkspaceRef
      ? findWorkspaceRow(
          tree?.projects.find((p) => p.project.id === activeWorkspaceRef.projectId)?.branches ?? [],
          activeWorkspaceRef.branch,
        )?.session?.id
      : undefined);
  const paneTarget: PaneTarget | null = (() => {
    if (pane.ctx) {
      if (pane.ctx.kind === "ws")
        return { kind: "ws", projectId: pane.ctx.projectId, branch: pane.ctx.branch, sessionId: pane.ctx.sessionId };
      return pane.ctx.kind === "wt"
        ? { kind: "wt", sessionId: pane.ctx.sessionId }
        : { kind: "agent", agentId: pane.ctx.agentId };
    }
    const s = splitSession ?? activeSession;
    if (s) return isWorkerSession(s) ? { kind: "wt", sessionId: s.id } : { kind: "agent", agentId: s.actor.id };
    if (activeWorkspaceRef) {
      return {
        kind: "ws",
        projectId: activeWorkspaceRef.projectId,
        branch: activeWorkspaceRef.branch,
        sessionId: activeWorkspaceSessionId,
      };
    }
    return null;
  })();

  const closePane = () =>
    setPane((x) => ({
      ...x,
      open: false,
      ctx: null,
      sticky: false,
      noAuto: paneTarget?.kind === "wt" ? true : x.noAuto,
    }));

  // A mobile overlay owns one transient history entry so Back closes it
  // instead of leaving the workspace. The ref distinguishes Back from a UI
  // close; only the latter needs to pop that entry itself.
  const overlayKind = sideOpen ? "side" : pane.open && width <= 820 ? "pane" : null;
  useEffect(() => {
    if (overlayKind && !overlayGuard.current) {
      window.history.pushState(null, "", window.location.href);
      overlayGuard.current = true;
    } else if (!overlayKind && overlayGuard.current) {
      overlayGuard.current = false;
      if (!overlayPopped.current) window.history.back();
    }
    overlayPopped.current = false;
  }, [overlayKind]);
  useEffect(() => {
    if (!overlayKind) return;
    const onPop = () => {
      if (!overlayGuard.current) return;
      overlayPopped.current = true;
      overlayGuard.current = false;
      if (overlayKind === "side") setSideOpen(false);
      else closePane();
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [overlayKind, closePane]);

  const quickProjectId =
    activeWorkspaceRef?.projectId ?? (activeSession?.place.project_id ?? null);
  // A deleted incarnation has no files; its name must not reach the live branch.
  const quickBranch =
    activeSession?.workspace_gone || (activeWorkspaceRef && isGoneWorkspace(activeWorkspaceRef.branch))
      ? null
      : (activeWorkspaceRef?.branch ?? activeSession?.place.branch ?? null);
  const quickRef = quickProjectId && quickBranch ? { projectId: quickProjectId, branch: quickBranch } : null;
  // Keep the global key handler reading the latest scope without re-subscribing.
  useEffect(() => {
    quickRefRef.current = quickProjectId && quickBranch ? { projectId: quickProjectId, branch: quickBranch } : null;
  }, [quickProjectId, quickBranch]);

  const route = routeFor(active);
  const tabCtx = {
    session: (id: string) => sessionOf(id),
    branchSession: (projectId: string, branch: string) => branchSessionOf(workspaceKey(projectId, branch)),
    workspaceTitle: (projectId: string, branch: string) =>
      tree?.projects.find((p) => p.project.id === projectId)?.branches.find((b) => b.name === branch && !b.main_checkout)
        ?.title ?? undefined,
    openAskCount,
  };
  // Disambiguate file tabs that share a basename by prefixing their parent dir.
  const filePathOf = (k: string): string | undefined => {
    const ref = workspaceRefOf(k);
    if (ref?.path) return ref.path;
    if (k.startsWith("file:")) return k.split(":").slice(2).join(":");
    return undefined;
  };
  const fileBasenames = tabs
    .map(filePathOf)
    .filter((p): p is string => !!p)
    .map((p) => p.split("/").pop() ?? "");
  const basenameCounts = new Map<string, number>();
  for (const n of fileBasenames) basenameCounts.set(n, (basenameCounts.get(n) ?? 0) + 1);
  const tabInfos = tabs.map((k) => {
    const r = routeFor(k);
    const info = r ? r.tab(k, tabCtx) : { key: k, title: k };
    const path = filePathOf(k);
    let title = info.title;
    if (path && (basenameCounts.get(info.title) ?? 0) > 1) {
      const parent = path.split("/").slice(-2, -1)[0];
      if (parent) title = `${parent}/${info.title}`;
    }
    return {
      ...info,
      title,
      preview: previewKey === k,
      dirty: !!dirtyKeys[k],
    };
  });

  const [paletteQuery, setPaletteQuery] = useState(first.params.get("palette") ?? "");
  const search = useSearch(palette === null ? "" : paletteQuery);
  const { data: workers } = useWorkers();
  const searchLookups = {
    agentDm: (id: string) => tree?.agents.find((a) => a.agent.id === id)?.agent.dm_session_id ?? undefined,
    workerPlugin: (id: string) => workers?.items.find((w) => w.id === id)?.plugin_id ?? undefined,
  };
  const openTarget = useCallback(
    (t: SearchTarget) => {
      if (t.kind === "session") openSession(t.id);
      else if (t.kind === "view") go(t.key, new URLSearchParams(t.params));
      else
        fetchAsk(qc, t.id).then(
          (a) => openSession(a.session_id),
          () => toastFn("找不到该事项"),
        );
    },
    [go, openSession, qc, toastFn],
  );
  const paletteItems = [
    ...usePaletteItems({ go, openSession, toggleTheme, tree, lookup }),
    // The rule treats this stable event callback as a ref during render.
    // eslint-disable-next-line react-hooks/refs
    ...searchItems(search.data, paletteQuery, (action) => searchTarget(action, searchLookups), openTarget),
  ];

  const sidebar = tree ? (
    <Sidebar
      activeKey={active}
      activeSessionId={activeWorkspaceRef ? params.get("session") ?? undefined : undefined}
      tree={tree}
      workerActor={workerActor}
      sessionOf={(id) => lookup(id)}
      mainMachineId={machines.mainId}
      openAgents={openAgents}
      openProjects={openProjects}
      openIdle={openIdle}
      quietOpen={quietOpen}
      dark={theme === "dark"}
      onGo={(k) => go(k)}
      onOpenSession={openSession}
      onOpenWorkspaceSession={(projectId, branch, sessionId) =>
        go(workspaceKey(projectId, branch), new URLSearchParams({ session: sessionId }))
      }
      onWorkspaceMenu={(anchor, projectId, b) =>
        workspaceActions.menu(anchor, {
          projectId,
          branch: b.name,
          label: (b.main_checkout ? b.live_branch : b.title) || b.name,
          mainCheckout: !!b.main_checkout,
          gone: !!b.workspace_gone,
          sessionId: b.session?.id ?? b.sessions?.[0]?.id ?? null,
        }, { full: true })
      }
      onOpenAgent={(id) => {
        const a = tree.agents.find((x) => x.agent.id === id);
        if (a?.agent.dm_session_id) openSession(a.agent.dm_session_id);
      }}
      onAgentMenu={sidebarMenus.agentMenu}
      onNewWithAgent={(id) => go("new", new URLSearchParams({ who: id }))}
      onChatMenu={sidebarMenus.chatMenu}
      onScheduleMenu={sidebarMenus.scheduleMenu}
      hasSchedule={sidebarMenus.hasSchedule}
      onProjectMenu={sidebarMenus.projectMenu}
      onToggleAgent={(id) => setAgentToggles((m) => ({ ...m, [id]: !openAgents[id] }))}
      onToggleProject={(id) => setProjectToggles((m) => ({ ...m, [id]: !openProjects[id] }))}
      onToggleIdle={(id) => setIdleToggles((m) => ({ ...m, [id]: !openIdle[id] }))}
      onToggleQuiet={() => setQuietOpen((v) => !v)}
      onNew={(project) => {
        const p = new URLSearchParams();
        if (project) p.set("project", project);
        go("new", p);
      }}
      onNewAgent={() => go("newbot")}
      onAddProject={() => go("new", new URLSearchParams({ mode: "project" }))}
      onPalette={(q) => setPalette(q ?? "")}
      onOpenPlugins={() => go("plug")}
      onOpenSettings={() => go("set")}
      onToggleTheme={toggleTheme}
      onMenu={menu.open}
      onMarkRead={readState.mark}
      onScreen={readState.onScreen}
      activeOnly={activeOnly}
      onToggleActiveOnly={() => setActiveOnly(!activeOnly)}
    />
  ) : (
    <aside className="side" id="side" />
  );

  return (
    <ShellContext.Provider value={shellApi}>
      <AppFrame
        theme={theme}
        forceMobile={mobile}
        busy={!!tree?.agents.some((a) => a.busy)}
        sideOpen={sideOpen}
        pane={pane}
        splitId={splitSession ? splitId : null}
        tabs={tabInfos}
        activeKey={active}
        sidebar={sidebar}
        onGoTab={(k) => go(k)}
        onCloseTab={closeTab}
        onPinTab={pinTab}
        onTabDragStart={(payload) => setDraggingTab(payload)}
        onTabDragEnd={() => setDraggingTab(null)}
        onNew={() => go("new")}
        onTogglePane={() =>
          pane.open ? closePane() : setPane((x) => ({ ...x, open: true, sticky: true, noAuto: false }))
        }
        onOpenSide={() => setSideOpen((v) => !v)}
        onPalette={() => setPalette("")}
        dragging={draggingTab}
        onDropCentre={(payload) => {
          setDraggingTab(null);
          if (payload.from !== "pane") return;
          const t = payload.target;
          const id = t.kind === "wt" ? t.sessionId : t.agentId;
          if (t.kind === "wt" && payload.tab === "changes") go(`diff:${t.sessionId}`);
          else go(`p:${t.kind}:${id}:${payload.tab}`);
        }}
        onDropPane={(payload) => {
          setDraggingTab(null);
          if (payload.from !== "centre") return;
          setParked((p) => (p.includes(payload.key) ? p : [...p, payload.key]));
          setPane((x) => ({ ...x, open: true, sticky: true, ctx: null, tab: `extra:${payload.key}` }));
        }}
        mainPane={route ? route.render(active, { gone, params }) : null}
        splitPane={
          splitSession ? (
            <>
              <SplitHeader
                title={isWorkerSession(splitSession) ? (splitSession.place.branch ?? splitSession.title) : splitSession.title}
                mono={isWorkerSession(splitSession)}
                state={splitSession.status === "running" ? "run" : splitSession.status === "waiting" ? "wait" : splitSession.status === "done" ? "done" : "idle"}
                onPromote={() => {
                  const id = splitSession.id;
                  setSplitId(null);
                  openSession(id);
                }}
                onClose={() => setSplitId(null)}
              />
              <SessionScreen key={`split:${splitSession.id}`} sessionId={splitSession.id} pane="split" />
            </>
          ) : undefined
        }
        rightPane={
          paneTarget ? (
            <RightPane
              target={paneTarget}
              tab={pane.tab as PaneTabId}
              onTab={(t) => setPane((x) => ({ ...x, tab: t }))}
              onClose={closePane}
              onTabDragStart={(payload) => setDraggingTab(payload)}
              onTabDragEnd={() => setDraggingTab(null)}
              parked={parked.map((key) => {
                const r = routeFor(key);
                const info = r ? r.tab(key, tabCtx) : { key, title: key };
                return { key, tabs: info };
              })}
              onUnpark={(key) => setParked((p) => p.filter((k) => k !== key))}
              renderParked={(key) => {
                const r = routeFor(key);
                return r ? r.render(key, { gone, params }) : null;
              }}
            />
          ) : null
        }
      />
      {palette !== null ? (
        <Palette
          items={paletteItems}
          initialQuery={palette}
          onQuery={setPaletteQuery}
          onClose={() => {
            setPalette(null);
            setPaletteQuery("");
          }}
        />
      ) : null}
      {quickOpen && quickRef ? (
        <QuickOpen projectId={quickRef.projectId} branch={quickRef.branch} onClose={() => setQuickOpen(false)} />
      ) : null}
      {menu.menu}
      {pendingClose ? (
        <DirtyFileDialog
          path={workspaceRefOf(pendingClose)?.path ?? agentDocRef(pendingClose)?.label ?? pendingClose}
          saving={saveBranchFile.isPending || writeAgentFile.isPending}
          error={closeError}
          onCancel={() => {
            setPendingClose(null);
            setCloseError(null);
          }}
          onDiscard={() => closeTabNow(pendingClose)}
          onSave={() => void saveAndClose()}
        />
      ) : null}
      <Toast key={toast?.n} message={toast?.text ?? null} />
      <LiveIndicator />
    </ShellContext.Provider>
  );
}

/**
 * Server search hits (`GET /api/search`) as palette entries; their hay is the
 * query so they always match. A hit the shell has no destination for is left out.
 */
function searchItems(
  data: ReturnType<typeof useSearch>["data"],
  q: string,
  targetOf: (action: string | undefined) => SearchTarget | null,
  open: (t: SearchTarget) => void,
): PaletteItem[] {
  if (!data || !q.trim()) return [];
  return data.groups.flatMap((g) =>
    g.items.flatMap((it) => {
      const target = targetOf(it.action);
      if (!target) return [];
      return [
        {
          id: targetId(target),
          group: g.kind === "action" ? "动作" : (g.label ?? g.kind),
          icon: <StateGlyph state={(it.state as never) ?? "idle"} />,
          label: it.title,
          right: it.subtitle ?? undefined,
          hay: `${q} ${it.title}`,
          onPick: () => open(target),
        },
      ];
    }),
  );
}

/** Palette entries: open asks, live sessions and branches, agents, actions; searched by name. */
function usePaletteItems({
  go,
  openSession,
  toggleTheme,
  tree,
  lookup,
}: {
  go: (k: ViewKey) => void;
  openSession: (id: string) => void;
  toggleTheme: () => void;
  tree: ReturnType<typeof useTree>["data"];
  lookup: (id: string) => Session | undefined;
}): PaletteItem[] {
  const qc = useQueryClient();
  const asks = qc.getQueryData<{ open_asks: Ask[] }>(qk.overview)?.open_asks ?? [];
  const items: PaletteItem[] = [];
  for (const a of asks.filter((x) => x.state === "open")) {
    items.push({
      id: `ask:${a.id}`,
      group: "待处理",
      icon: <StateGlyph state="wait" />,
      label: a.title ?? a.question,
      right: lookup(a.session_id)?.actor.name,
      hay: `${a.title ?? ""} ${a.question}`,
      top: true,
      onPick: () => openSession(a.session_id),
    });
  }
  for (const a of tree?.agents ?? []) {
    for (const s of a.sessions) {
      if (s.id === a.agent.dm_session_id) continue;
      items.push({
        id: `session:${s.id}`,
        group: "对话",
        icon: <StateGlyph state={s.status} />,
        label: s.title,
        right: [a.agent.name, s.time_label].filter(Boolean).join(" · "),
        hay: `${s.title} ${a.agent.name}`,
        top: s.status !== "idle" || s.today,
        onPick: () => openSession(s.id),
      });
    }
  }
  for (const p of tree?.projects ?? []) {
    for (const b of p.branches) {
      if (!b.session) continue;
      items.push({
        id: `session:${b.session.id}`,
        group: "分支",
        icon: <StateGlyph state={b.session.status} />,
        label: `${p.project.id} / ${workspaceTitle(workspaceRouteBranch(b))}`,
        mono: true,
        hay: `${p.project.id} ${b.name}`,
        top: b.session.status !== "idle",
        onPick: () => openSession(b.session!.id),
      });
    }
  }
  for (const a of tree?.agents ?? []) {
    items.push({
      id: a.agent.dm_session_id ? `session:${a.agent.dm_session_id}` : `bot:${a.agent.id}`,
      group: "Bot",
      icon: <Aic actor={agentActor(a.agent)} size="sm" />,
      label: a.agent.name,
      hay: a.agent.name,
      top: true,
      onPick: () => a.agent.dm_session_id && openSession(a.agent.dm_session_id),
    });
  }
  items.push(
    { id: "view:new", group: "动作", icon: <Icon name="edit" />, label: "新建对话", hay: "新建对话 新的", top: true, onPick: () => go("new") },
    { id: "view:usage", group: "动作", icon: <Icon name="bars" />, label: "用量", hay: "用量", top: true, onPick: () => go("usage") },
    { id: "view:plug", group: "动作", icon: <Icon name="plug" />, label: "插件", hay: "插件", top: true, onPick: () => go("plug") },
    { id: "view:set", group: "动作", icon: <Icon name="sliders" />, label: "设置", hay: "设置", top: true, onPick: () => go("set") },
    {
      id: "theme",
      group: "动作",
      icon: <Icon name="moon" />,
      label: "切换深色/浅色",
      hay: "深色 浅色 换深浅",
      top: true,
      onPick: toggleTheme,
    },
  );
  return items;
}

const AGENT_FILE_LABELS: Record<string, string> = { agent: "SOUL.md", owner: "USER.md", index: "MEMORY.md" };

/** The agent file a `doc:<agent>:<file id>` tab edits. */
function agentDocRef(key: ViewKey): { agentId: string; fileId: string; label: string } | null {
  if (!key.startsWith("doc:")) return null;
  const [, agentId, ...rest] = key.split(":");
  const fileId = rest.join(":");
  if (!agentId || !fileId) return null;
  return { agentId, fileId, label: AGENT_FILE_LABELS[fileId] ?? fileId };
}
