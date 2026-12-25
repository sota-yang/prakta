import { createContext, useCallback, useContext, type ReactNode } from "react";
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
  /** Does it while the box is still there: a failure is said in it and costs nothing that was filled in. */
  submit?: (values: Record<string, unknown>) => Promise<unknown>;
  /** What is said when `submit` failed without a reason for the owner. */
  failed?: string;
  /** `submit` may take minutes: the box can be closed meanwhile, and it is answered once that is done. */
  slow?: boolean;
}

const HAN = /[㐀-鿿]/;

/** Why something failed: the reason given only when it is in the owner's language. */
export const reasonOf = (error: unknown, fallback = "操作失败，请重试") =>
  error instanceof Error && HAN.test(error.message) ? error.message : fallback;

/** What every page shares: menus, dialogs, messages, and what is shown around it. */
export interface Shell {
  menu: (at: MenuAnchor, entries: MenuEntry[], options?: MenuOptions) => void;
  /** What was filled in, or null when it was cancelled. */
  ask: (spec: DialogSpec) => Promise<Record<string, unknown> | null>;
  toast: (message: string) => void;
  /** `toast` for a failed call, in the words of `reasonOf`. */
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
  /** Used with fingers: no pointer to pass over things, and a keyboard on the screen. */
  touch: boolean;
  theme: Theme;
  /** What `theme` comes to on this screen. */
  dark: boolean;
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

/** Waits for something to be saved: whether it was, and said when it was not. */
export function useSaving(): (work: Promise<unknown>, told?: string) => Promise<boolean> {
  const { failed, toast } = useShell();
  return useCallback(
    async (work, told) => {
      try {
        await work;
        if (told) toast(told);
        return true;
      } catch (error) {
        failed(error, "保存失败，请重试");
        return false;
      }
    },
    [failed, toast],
  );
}
