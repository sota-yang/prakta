import { createContext, useContext } from "react";
import type { MenuItem } from "../components/Menu";
import type { DisclosureState } from "../components/Timeline";
import type { DraftStore } from "./drafts";
import type { ViewKey } from "./router";

/** A right-pane tab: the shell's own (`term`, `browser`, `afiles`) or a plugin panel id;
 *  one the pane does not have falls back to its first tab. */
export type PaneTabId = string;

/** Navigation and shared UI services the views call into. */
export interface Shell {
  width: number;
  mobile: boolean;
  /** Navigate to a centre tab. `preview` replaces the single preview tab; `pin` pins it. */
  go: (
    key: ViewKey,
    params?: URLSearchParams,
    opts?: { preview?: boolean; pin?: boolean; history?: "push" | "replace" },
  ) => void;
  closeTab: (key: ViewKey) => void;
  /** Mark a file tab dirty/clean so the strip shows a dot and preview replacement is blocked. */
  setTabDirty: (key: ViewKey, dirty: boolean) => void;
  /** Pin a preview tab (double-click). */
  pinTab: (key: ViewKey) => void;
  /** The owner's theme choice; "auto" follows the system. */
  themePref: "auto" | "light" | "dark";
  /** Choose a theme: applied at once, saved to the server's appearance setting. */
  setTheme: (t: "auto" | "light" | "dark") => void;
  openSession: (id: string) => void;
  /** Opens a session beside the current one (split), or as a tab when too narrow. */
  split: (id: string) => void;
  openWorkerPane: (sessionId: string, tab?: PaneTabId) => void;
  openWorkspacePane: (projectId: string, branch: string, tab?: PaneTabId) => void;
  openAgentPane: (agentId: string, tab?: PaneTabId) => void;
  /** Unfold the tree's 其余 group (projects with no branches yet, such as one just added). */
  showQuietProjects: () => void;
  answer: (askId: string, index: number, text?: string) => Promise<void>;
  /** Persist an ask card's editable draft; failures stay silent (draft keeps typing). */
  saveAskDraft: (askId: string, draft: string) => void;
  toast: (message: string) => void;
  menu: (anchor: HTMLElement, items: MenuItem[]) => void;
  /** Composer drafts by key (`useDraft` reads one). */
  drafts: DraftStore;
  disclosure: DisclosureState;
  /** One-shot deep-link params for the view that was linked to. */
  params: URLSearchParams;
}

export const ShellContext = createContext<Shell | null>(null);

export function useShell(): Shell {
  const s = useContext(ShellContext);
  if (!s) throw new Error("useShell outside the shell");
  return s;
}
