import { createContext, useContext, type ReactNode } from "react";
import type { DraftStore } from "../conversation/drafts";
import type { MenuAnchor, MenuEntry, MenuOptions } from "../ui/Menu";
import type { Field } from "../ui/fields";

export type Theme = "auto" | "light" | "dark";

export interface DialogSpec {
  title: string;
  note?: ReactNode;
  fields?: Field[];
  /** What the fields hold at first. */
  values?: Record<string, unknown>;
  confirm?: string;
  danger?: boolean;
}

/** What every page shares: menus, dialogs, messages, and what is shown around it. */
export interface Shell {
  menu: (at: MenuAnchor, entries: MenuEntry[], options?: MenuOptions) => void;
  /** What was filled in, or null when it was cancelled. */
  ask: (spec: DialogSpec) => Promise<Record<string, unknown> | null>;
  toast: (message: string) => void;
  /** `toast` for a failed call: what the server said, else `fallback`. */
  failed: (error: unknown, fallback?: string) => void;
  search: () => void;
  drafts: DraftStore;
  left: { open: boolean; toggle: () => void };
  /** The right column; a page decides what is in it. */
  pane: { open: boolean; set: (open: boolean) => void };
  /** Under 1180 px the right column covers the page. */
  narrow: boolean;
  /** Under 720 px the left column covers it too. */
  phone: boolean;
  theme: Theme;
  setTheme: (theme: Theme) => void;
  movement: boolean;
  setMovement: (on: boolean) => void;
}

export const ShellContext = createContext<Shell | null>(null);

export function useShell(): Shell {
  const shell = useContext(ShellContext);
  if (!shell) throw new Error("useShell outside the shell");
  return shell;
}
