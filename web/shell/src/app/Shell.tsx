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
import { AppFrame, SplitHeader, closedPane, type PaneState } from "../components/AppFrame";
import type { TabDrag } from "./tabDrag";
import { Aic } from "../components/Avatar";
import { useMenu } from "../components/Menu";
import { Palette, type PaletteItem } from "../components/Palette";
import { QuickOpen } from "../components/QuickOpen";
import { Sidebar, agentActor, type UiMode } from "../components/Sidebar";
import { StateGlyph } from "../components/StateGlyph";
import type { DisclosureState } from "../components/Timeline";
import { useWorkspaceActions } from "../components/WorkspaceHeader";
import { useSidebarMenus } from "./sidebarMenus";
import { LiveIndicator } from "../components/LiveIndicator";
import { Toast } from "../components/Toast";
import { paneCoexistsWithSplit, panelFloats, splitAllowed } from "../components/panePolicy";
import { Button } from "../components/controls";
import { useMemorySet } from "../hooks/useMemorySet";
import { useStoredFlag } from "../hooks/useStoredFlag";
import { useBreakpoints } from "../hooks/useWidth";
import { Icon, type IconName } from "../icons";
import { SessionScreen } from "../views/SessionScreen";
import { RightPane, usePaneTabs, type PaneTarget } from "../views/RightPane";
import { conversationRows, workspaceLabel, type ConversationRow, type ListGrouping } from "./conversationList";
import { DraftStore } from "./drafts";
import { DirtyFileDialog } from "./DirtyFileDialog";
import { clearFileDraft, readFileBase, readFileDraft } from "./fileDrafts";
import { useSessionLookup, useMachinesInfo, useWorkerActor } from "./lookups";
import {
  findWorkspaceRow,
  hashFor,
  isGoneWorkspace,
  parseHash,
  viewFor,
  workspaceKey,
  workspaceRef,
  workspaceRefOf,
  workspaceRouteBranch,
  type ViewKey,
} from "./router";
import { routeFor } from "./routes";
import { HIT_GROUP, searchTarget, targetId, type SearchTarget } from "./searchHits";
import { ShellContext, type Shell as ShellApi } from "./shellContext";
import { useNotifications } from "./useNotifications";
import { useReadState } from "./useReadState";
import { useQueryClient } from "@tanstack/react-query";
import { qk } from "../api/liveCache";
import { fingerprint } from "../components/FileEditor";

export type Theme = "light" | "dark";
export type ThemePref = Theme | "auto";

const THEME_KEY = "prakta-theme";
const TABS_KEY = "prakta-tabs";
const MODE_KEY = "prakta-mode";
const GROUPING_KEY = "prakta-grouping";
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

/** 普通 or 专业 before the server's answer arrives: `?mode=`, else the last one seen here. */
export function initialMode(params: URLSearchParams): UiMode {
  const mode = params.get("mode");
  if (mode === "pro" || mode === "simple") return mode;
  return typeof localStorage !== "undefined" && localStorage.getItem(MODE_KEY) === "pro" ? "pro" : "simple";
}

function savedGrouping(): ListGrouping {
  const saved = typeof localStorage !== "undefined" ? localStorage.getItem(GROUPING_KEY) : null;
  return saved === "project" || saved === "assistant" ? saved : "time";
}

/** Views that share one side panel: a branch with its files and diffs, else the view alone. */
function paneScope(key: ViewKey): ViewKey {
  const ref = workspaceRefOf(key);
  return ref ? workspaceKey(ref.projectId, ref.branch) : key;
}

/** The panel a link asks for: `?pane=<tab>`, `?pane=0` closed. */
function linkedPane(params: URLSearchParams): PaneState | null {
  const tab = params.get("pane");
  if (!tab) return null;
  if (tab === "0") return closedPane;
  return { open: true, tab: tab === "diff" ? "changes" : tab, ctx: null };
}

/**
 * The signed-in shell: the conversation list, the view on screen with an
 * optional split, and the side panel of the conversation in focus. The URL
 * hash names the view and carries one-shot deep-link state
 * (`?pane=files&split=w502&menu=model`).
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
  const [mode, setMode] = useState<UiMode>(() => initialMode(first.params));
  const pro = mode === "pro";
  // The server's appearance setting is the owner's choice; it wins once it
  // arrives unless the link pins one (adjusted during render, once).
  const [appearanceApplied, setAppearanceApplied] = useState(false);
  if (!appearanceApplied && appearance.data) {
    setAppearanceApplied(true);
    if (!first.params.get("theme")) setThemePref(appearance.data.theme);
    if (!/^(simple|pro)$/.test(first.params.get("mode") ?? "")) setMode(appearance.data.mode);
  }
  const restored = useMemo(() => savedTabs(), []);
  const explicitTabs = (first.params.get("tabs") ?? "").split(",").filter(Boolean);
  const restorable = !explicitTabs.length && pro;
  const [tabs, setTabs] = useState<ViewKey[]>(() => {
    // An explicit `?tabs=` link wins; otherwise reopen what the last visit left.
    const extra = explicitTabs;
    return [...new Set(["home", ...(restorable ? restored.tabs : []), ...extra, first.key])];
  });
  // In pro mode a bare `#/` reopens the last active tab; any other link stays authoritative.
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
  // Each conversation keeps its own panel; none opens until the owner opens it.
  const [panes, setPanes] = useState<Record<ViewKey, PaneState>>(() => {
    const linked = linkedPane(first.params);
    return linked ? { [paneScope(active)]: linked } : {};
  });
  const [paneFull, setPaneFull] = useState(false);
  const pane = panes[paneScope(active)] ?? closedPane;
  const setPane = useCallback(
    (next: Partial<PaneState>, key: ViewKey = active) =>
      setPanes((all) => {
        const scope = paneScope(key);
        return { ...all, [scope]: { ...(all[scope] ?? closedPane), ...next } };
      }),
    [active],
  );
  const [sideOpen, setSideOpen] = useState(first.params.get("side") === "1");
  const [palette, setPalette] = useState<string | null>(first.params.get("palette"));
  const [drafts] = useState(() => new DraftStore());
  const [toast, setToast] = useState<{ text: string; n: number } | null>(null);
  const [grouping, setGrouping] = useState<ListGrouping>(savedGrouping);
  const [sideClosed, setSideClosed] = useStoredFlag("prakta-side-closed", false);
  const [newsOnly, setNewsOnly] = useStoredFlag("prakta-news-only", false);

  const opened = useMemorySet();
  const disclosure: DisclosureState = useMemo(
    () => ({
      // Every work block starts as a one-line status, live or finished; only
      // an explicit open reveals its steps.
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

  const go = useCallback(
    (
      target: ViewKey,
      p: URLSearchParams = new URLSearchParams(),
      opts: { preview?: boolean; pin?: boolean; history?: "push" | "replace" } = {},
    ) => {
      const key = viewFor(target, p);
      historyMode.current = opts.history ?? "push";
      const opensFile = /^(wf|wd):/.test(key);
      const closesMobileOverlay = sideOpen || (pane.open && mobile && opensFile);
      if (closesMobileOverlay && overlayGuard.current) {
        // Replace the transient Back entry with the destination instead of
        // later popping back to the underlying session.
        historyMode.current = "replace";
        overlayGuard.current = false;
      }
      const keyOpen = tabs.includes(key);
      // Simple mode shows one view: the others close, except those holding unsaved text.
      if (!pro) setTabs((t) => [...new Set(["home", ...t.filter((k) => dirtyKeys[k]), key])]);
      // A single-click file open replaces the current preview tab unless that
      // preview is dirty (unsaved work pins it) or the target is already open.
      const replacePreview =
        pro &&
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
      } else if (pro && !keyOpen) {
        setTabs((t) => [...t, key]);
        if (opts.preview) setPreviewKey(key);
      }
      // An already-open tab is just activated; do not re-mark it as preview.
      if (opts.pin) setPreviewKey((pk) => (pk === key ? null : pk));
      setActive(key);
      setParams(p);
      setSideOpen(false);
      setSplitId(p.get("split"));
      setPaneFull(false);
      const linked = linkedPane(p);
      if (linked) setPane(linked, key);
      // A floating panel would hide what was just opened.
      else if (panelFloats(width) && (opensFile || paneScope(key) !== paneScope(active))) setPane({ open: false }, key);
      // The file list stays beside the file opened from it.
      else if (opensFile && pane.open) setPane(pane, key);
    },
    [pro, previewKey, dirtyKeys, tabs, drafts, width, mobile, sideOpen, pane, setPane, active],
  );

  /** The way back out of a view: the last one, or home for a link opened cold. */
  const back = useCallback(() => {
    if ((window.history.state as { depth?: number } | null)?.depth) window.history.back();
    else go("home");
  }, [go]);

  const setTabDirty = useCallback((key: ViewKey, dirty: boolean) => {
    setDirtyKeys((m) => (m[key] === dirty ? m : { ...m, [key]: dirty }));
    // Editing a preview promotes it to a pinned tab.
    if (dirty) setPreviewKey((pk) => (pk === key ? null : pk));
  }, []);

  const pinTab = useCallback((key: ViewKey) => {
    setPreviewKey((pk) => (pk === key ? null : pk));
  }, []);

  // A linked split opens once its session is known (adjusted during render, once).
  const [linkedSplit, setLinkedSplit] = useState(() => first.params.get("split"));
  if (linkedSplit && sessionOf(linkedSplit)) {
    setLinkedSplit(null);
    setSplitId(linkedSplit);
  }

  // Hash <-> active tab. Compare the full canonical hash so adding a query
  // param on the same key (e.g. `?session=` while switching workspace sessions)
  // is still written.
  useEffect(() => {
    const want = hashFor(active, params);
    if (window.location.hash !== want) {
      // How many views deep this entry is, for `back`.
      const depth = (window.history.state as { depth?: number } | null)?.depth ?? 0;
      if (historyMode.current === "push") window.history.pushState({ depth: depth + 1 }, "", want);
      else window.history.replaceState({ depth }, "", want);
    }
    historyMode.current = "replace";
  }, [active, params]);
  useEffect(() => {
    const onHash = () => {
      const loc = parseHash(window.location.hash);
      go(loc.key, loc.params, { history: "replace" });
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
  useEffect(() => {
    localStorage.setItem(MODE_KEY, mode);
  }, [mode]);
  const chooseMode = useCallback(
    (m: UiMode) => {
      setMode(m);
      if (m === "simple") setSplitId(null);
      saveTheme({ mode: m }, { onError: () => toastFn("界面模式保存失败") });
    },
    [saveTheme, toastFn],
  );

  // Global keys: ⌘⇧O / Ctrl+Shift+O opens 新对话; ⌘K / Ctrl K toggles the palette;
  // Ctrl/Cmd+P quick-opens files; Esc closes overlays/split.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.shiftKey && e.key.toLowerCase() === "o") {
        e.preventDefault();
        go("home");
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

  /** A coding conversation opens in its workspace, where its row in the list leads too. */
  const openSession = useCallback(
    (id: string) => {
      for (const { project, branches } of tree?.projects ?? []) {
        const row = branches.find((b) => (b.sessions?.length ? b.sessions : b.session ? [b.session] : []).some((s) => s.id === id));
        if (row) {
          go(workspaceKey(project.id, workspaceRouteBranch(row)), new URLSearchParams({ session: id }));
          return;
        }
      }
      // One just started is not in the tree yet, but its record says where it works.
      const s = sessionOf(id);
      if (s && isWorkerSession(s) && s.place.project_id && s.place.branch && !s.workspace_gone && !s.own_terminal) {
        go(workspaceKey(s.place.project_id, s.place.branch), new URLSearchParams({ session: id }));
        return;
      }
      go(`s:${id}`);
    },
    [go, tree, sessionOf],
  );

  const split = useCallback(
    (id: string) => {
      if (!splitAllowed(width)) {
        openSession(id);
        return;
      }
      setSplitId(id);
      if (!paneCoexistsWithSplit(width)) setPane({ open: false });
    },
    [width, openSession, setPane],
  );

  const answer = useCallback(
    (askId: string, index: number, text?: string): Promise<void> => {
      const ask =
        qc.getQueryData<Ask>(qk.ask(askId)) ??
        qc.getQueryData<{ open_asks: Ask[] }>(qk.overview)?.open_asks.find((a) => a.id === askId);
      if (ask && ask.state !== "open") return Promise.resolve();
      const body = index >= 0 ? { option_index: index } : { text: text ?? "" };
      return answerMut.mutateAsync({ askId, answer: body }).then(
        (r) => {
          // Home's card goes away with the answer; the conversation keeps a record of its own.
          if (active === "home") toastFn(`已回答：${answerText(r.ask)}`);
        },
        (e) => {
          toastFn("回答失败，请重试");
          throw e;
        },
      );
    },
    [qc, answerMut, active, toastFn],
  );

  const activeSession = active.startsWith("s:")
    ? sessionOf(active.slice(2))
    : active.startsWith("w:")
      ? branchSessionOf(active)
      : undefined;
  const splitSession = splitId ? sessionOf(splitId) : undefined;
  const activeWorkspaceRef = workspaceRefOf(active);
  const shownId = active.startsWith("s:")
    ? active.slice(2)
    : active.startsWith("w:")
      ? (params.get("session") ?? workspaceSessionId(active))
      : undefined;

  const paneTarget: PaneTarget | null = (() => {
    if (pane.ctx) return pane.ctx;
    const s = splitSession ?? (activeWorkspaceRef ? undefined : activeSession);
    if (s) return isWorkerSession(s) ? { kind: "wt", sessionId: s.id } : { kind: "agent", agentId: s.actor.id, sessionId: s.id };
    if (activeWorkspaceRef) {
      return {
        kind: "ws",
        projectId: activeWorkspaceRef.projectId,
        branch: activeWorkspaceRef.branch,
        sessionId:
          params.get("session") ??
          workspaceSessionId(workspaceKey(activeWorkspaceRef.projectId, activeWorkspaceRef.branch)),
      };
    }
    if (active.startsWith("doc:")) return { kind: "agent", agentId: active.split(":")[1]! };
    return null;
  })();
  const paneTabs = usePaneTabs(paneTarget, pro, pane.ctx || linkedPane(params) ? pane.tab : undefined);
  // Not known yet counts as available, so a linked panel does not flash away.
  const paneAvailable = !!paneTarget && (paneTabs === undefined ? pane.open : paneTabs.length > 0 || parked.length > 0);
  const closePane = useCallback(() => {
    setPane({ open: false });
    setPaneFull(false);
  }, [setPane]);
  const togglePane = useCallback(
    () => (pane.open ? closePane() : setPane({ open: true })),
    [pane.open, closePane, setPane],
  );

  const saveDraft = draftMut.mutate;
  // One object while nothing it holds changes: every view reads it from context.
  const shellApi: ShellApi = useMemo(
    () => ({
      width,
      mobile,
      mode,
      pro,
      setMode: chooseMode,
      go,
      back,
      closeTab,
      setTabDirty,
      pinTab,
      themePref,
      setTheme: chooseTheme,
      openSession,
      split,
      pane: { open: pane.open, available: paneAvailable, toggle: togglePane },
      openWorkerPane: (sessionId, tab = "changes", path) =>
        setPane({
          open: true,
          ctx: sessionId === shownId ? null : { kind: "wt", sessionId },
          tab: tab === "diff" ? "changes" : tab,
          file: path ? { path } : undefined,
        }),
      openWorkspacePane: (projectId, branch, tab = "changes", path) =>
        setPane({ open: true, ctx: { kind: "ws", projectId, branch }, tab, file: path ? { path } : undefined }),
      openAgentPane: (agentId, tab = "afiles") => setPane({ open: true, ctx: { kind: "agent", agentId }, tab }),
      answer,
      saveAskDraft: (askId, draft) => void saveDraft({ askId, draft }),
      toast: toastFn,
      menu: menu.open,
      drafts,
      disclosure,
      params,
    }),
    [width, mobile, mode, pro, chooseMode, go, back, closeTab, setTabDirty, pinTab, themePref, chooseTheme, openSession, split, pane.open, paneAvailable, togglePane, setPane, shownId, answer, saveDraft, toastFn, menu.open, drafts, disclosure, params],
  );
  const workspaceActions = useWorkspaceActions(shellApi);
  const treeAgents = useMemo(() => tree?.agents.map((a) => a.agent) ?? [], [tree]);
  const sidebarMenus = useSidebarMenus(shellApi, treeAgents);

  // Deep-link menus on a session (`?menu=model|color|amodel`).
  const menuParam = params.get("menu");
  useEffect(() => {
    if (!menuParam || !active.startsWith("s:")) return;
    const sel =
      menuParam === "model" ? ".comp .modelchip" : menuParam === "color" ? ".rctx .avb" : menuParam === "amodel" ? ".rctx .pick" : null;
    if (!sel) return;
    const t = window.setTimeout(() => document.querySelector<HTMLElement>(sel)?.click(), 300);
    return () => window.clearTimeout(t);
  }, [menuParam, active]);

  const readState = useReadState([shownId, splitSession?.id], () => toastFn("标记失败，请重试"));
  useNotifications(go);

  // A mobile overlay owns one transient history entry so Back closes it
  // instead of leaving the workspace. The ref distinguishes Back from a UI
  // close; only the latter needs to pop that entry itself.
  const overlayKind = sideOpen ? "side" : pane.open && paneAvailable && mobile ? "pane" : null;
  useEffect(() => {
    if (overlayKind && !overlayGuard.current) {
      window.history.pushState(window.history.state, "", window.location.href);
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
  const rows = useMemo(() => (tree ? conversationRows(tree) : []), [tree]);
  const tabCtx = {
    session: (id: string) => sessionOf(id),
    branchSession: (projectId: string, branch: string) => branchSessionOf(workspaceKey(projectId, branch)),
    workspaceTitle: (projectId: string, branch: string) => {
      const row = findWorkspaceRow(tree?.projects.find((p) => p.project.id === projectId)?.branches ?? [], branch);
      if (!row) return undefined;
      if (row.main_checkout) return "本地代码";
      return row.workspace_gone ? `${workspaceLabel(row)}（已删除）` : workspaceLabel(row);
    },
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

  const openRow = useCallback(
    (r: ConversationRow) => {
      if (r.workspace) go(r.key, r.sessionId ? new URLSearchParams({ session: r.sessionId }) : undefined);
      else openSession(r.id);
    },
    [go, openSession],
  );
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
    ...usePaletteItems({ go, openRow, openSession, toggleTheme, tree, rows, lookup }),
    // The rule treats this stable event callback as a ref during render.
    // eslint-disable-next-line react-hooks/refs
    ...searchItems(search.data, paletteQuery, (action) => searchTarget(action, searchLookups), openTarget),
  ];

  const rowMenu = (anchor: HTMLElement, r: ConversationRow) => {
    const read = { unread: r.unread, onToggle: () => readState.mark(r.session.id, r.unread) };
    const w = r.workspace;
    if (w) {
      workspaceActions.menu(
        anchor,
        {
          projectId: w.projectId,
          branch: w.branch.name,
          label: r.title,
          mainCheckout: !!w.branch.main_checkout,
          gone: !!w.branch.workspace_gone,
          sessionId: r.session.id,
        },
        {
          lead: [
            { label: r.unread ? "标为已读" : "标为未读", icon: <Icon name="dot" />, onPick: read.onToggle },
            ...(w.branch.workspace_gone
              ? []
              : [
                  {
                    label: "在这里再开一个对话",
                    icon: <Icon name="plus" />,
                    onPick: () => go("home", new URLSearchParams({ project: w.projectId, branch: w.branch.name })),
                  },
                ]),
          ],
        },
      );
    } else if (r.kind === "scheduled" && sidebarMenus.hasSchedule(r.session.id)) sidebarMenus.scheduleMenu(anchor, r.session);
    else sidebarMenus.chatMenu(anchor, r.session, read);
  };
  const sidebar = tree ? (
    <Sidebar
      tree={tree}
      activeKey={active}
      activeSessionId={activeWorkspaceRef ? (params.get("session") ?? undefined) : undefined}
      mode={mode}
      grouping={grouping}
      dark={theme === "dark"}
      mainMachineId={machines.mainId}
      workerActor={workerActor}
      onScreen={readState.onScreen}
      newsOnly={newsOnly}
      onGo={go}
      onOpen={openRow}
      onNew={(project) => go("home", project ? new URLSearchParams({ project }) : undefined)}
      onAddProject={() => go("new", new URLSearchParams({ mode: "project" }))}
      onPalette={() => setPalette("")}
      onMode={chooseMode}
      onGrouping={(g) => {
        localStorage.setItem(GROUPING_KEY, g);
        setGrouping(g);
      }}
      onNewsOnly={setNewsOnly}
      onToggleTheme={toggleTheme}
      onCollapse={mobile ? undefined : () => setSideClosed(true)}
      onRowMenu={rowMenu}
      onAgentMenu={sidebarMenus.agentMenu}
      onProjectMenu={sidebarMenus.projectMenu}
    />
  ) : (
    <aside className="side" id="side" />
  );
  const activeTab = tabInfos.find((t) => t.key === active);
  const unsaved = pro ? [] : tabInfos.filter((t) => t.dirty && t.key !== active);

  return (
    <ShellContext.Provider value={shellApi}>
      <AppFrame
        mode={mode}
        forceMobile={mobile}
        busy={!!tree?.agents.some((a) => a.busy)}
        sideOpen={sideOpen}
        sideClosed={sideClosed}
        pane={pane}
        paneFull={paneFull}
        splitId={splitSession ? splitId : null}
        tabs={pro ? tabInfos : activeTab ? [activeTab] : []}
        activeKey={active}
        sidebar={sidebar}
        viewTitle={route?.header ? undefined : activeTab?.title}
        notice={
          unsaved.length ? (
            <div className="unsaved" role="status">
              <span className="el">「{unsaved[0]!.title}」有没保存的更改</span>
              <Button size="sm" onClick={() => go(unsaved[0]!.key)}>
                回去看
              </Button>
              <Button size="sm" variant="quiet" onClick={() => closeTab(unsaved[0]!.key)}>
                处理
              </Button>
            </div>
          ) : null
        }
        onGoTab={(k) => go(k)}
        onCloseTab={closeTab}
        onPinTab={pinTab}
        onTabDragStart={(payload) => setDraggingTab(payload)}
        onTabDragEnd={() => setDraggingTab(null)}
        onNew={() => go("home")}
        onBack={back}
        onTogglePane={togglePane}
        onOpenSide={() => setSideOpen((v) => !v)}
        onCloseSide={setSideClosed}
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
          setPane({ open: true, ctx: null, tab: `extra:${payload.key}` });
        }}
        mainPane={route ? route.render(active, { params }) : null}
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
          paneTarget && paneAvailable ? (
            <RightPane
              target={paneTarget}
              tabs={paneTabs}
              tab={pane.tab}
              file={pane.file}
              other={!!pane.ctx}
              onTab={(tab) => setPane({ tab })}
              onClose={closePane}
              full={paneFull}
              onFull={setPaneFull}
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
                return r ? r.render(key, { params }) : null;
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
          group: HIT_GROUP[g.kind] ?? g.label ?? g.kind,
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

/** Palette entries: open asks, every conversation, assistants, actions; searched by name. */
function usePaletteItems({
  go,
  openRow,
  openSession,
  toggleTheme,
  tree,
  rows,
  lookup,
}: {
  go: (k: ViewKey) => void;
  openRow: (r: ConversationRow) => void;
  openSession: (id: string) => void;
  toggleTheme: () => void;
  tree: ReturnType<typeof useTree>["data"];
  rows: ConversationRow[];
  lookup: (id: string) => Session | undefined;
}): PaletteItem[] {
  const qc = useQueryClient();
  const asks = qc.getQueryData<{ open_asks: Ask[] }>(qk.overview)?.open_asks ?? [];
  const items: PaletteItem[] = [];
  for (const a of asks.filter((x) => x.state === "open")) {
    items.push({
      id: `ask:${a.id}`,
      group: "需要你",
      icon: <StateGlyph state="wait" />,
      label: a.title ?? a.question,
      right: lookup(a.session_id)?.actor.name,
      hay: `${a.title ?? ""} ${a.question}`,
      top: true,
      onPick: () => openSession(a.session_id),
    });
  }
  for (const r of rows) {
    if (r.kind === "main") continue;
    const w = r.workspace;
    items.push({
      id: `session:${r.session.id}`,
      group: "对话",
      icon: <StateGlyph state={r.status} />,
      label: r.title,
      right: [r.agent?.name ?? w?.projectId, r.session.time_label].filter(Boolean).join(" · "),
      hay: `${r.title} ${r.agent?.name ?? ""} ${w ? `${w.projectId} ${w.branch.name}` : ""}`,
      top: r.status !== "idle" || r.today,
      onPick: () => openRow(r),
    });
  }
  for (const a of tree?.agents ?? []) {
    items.push({
      id: a.agent.dm_session_id ? `session:${a.agent.dm_session_id}` : `bot:${a.agent.id}`,
      group: "助手",
      icon: <Aic actor={agentActor(a.agent)} size="sm" />,
      label: a.agent.name,
      hay: a.agent.name,
      top: true,
      onPick: () => a.agent.dm_session_id && openSession(a.agent.dm_session_id),
    });
  }
  const action = (id: string, icon: IconName, label: string, hay: string, onPick: () => void): PaletteItem => ({
    id,
    group: "动作",
    icon: <Icon name={icon} />,
    label,
    hay,
    top: true,
    onPick,
  });
  items.push(
    action("view:new", "edit", "新对话", "新对话 新建对话", () => go("home")),
    action("view:usage", "bars", "用量", "用量", () => go("usage")),
    action("view:bots", "assistants", "助手", "助手 bot agent", () => go("bots")),
    action("view:plug", "plug", "插件", "插件", () => go("plug")),
    action("view:set", "sliders", "设置", "设置", () => go("set")),
    action("theme", "moon", "切换深浅色", "深色 浅色 换深浅", toggleTheme),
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
