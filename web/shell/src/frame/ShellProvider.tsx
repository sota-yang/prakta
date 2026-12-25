import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { useAppearanceSettings, useSaveAppearance } from "../api/queries";
import { DraftStore } from "../conversation/drafts";
import { Menu, type MenuSpec } from "../ui/Menu";
import { FieldDialog } from "./FieldDialog";
import { SearchDialog } from "./SearchDialog";
import { namesPane, PANE_ASKED, paneStep } from "./route";
import { reasonOf, ShellContext, type DialogSpec, type Shell, type Theme } from "./shell";

const THEME_KEY = "prakta-theme";
const LEFT_KEY = "prakta-left";
const NARROW = "(max-width: 1180px)";

function useMedia(query: string): boolean {
  const list = useMemo(() => window.matchMedia?.(query), [query]);
  return useSyncExternalStore(
    useCallback(
      (cb) => {
        list?.addEventListener("change", cb);
        return () => list?.removeEventListener("change", cb);
      },
      [list],
    ),
    () => list?.matches ?? false,
  );
}

/** The theme seen here last, for the time before the server's answer. */
export function savedTheme(): Theme {
  const saved = localStorage.getItem(THEME_KEY);
  return saved === "light" || saved === "dark" ? saved : "auto";
}

/** Puts the theme on the document, following the system for `auto`. */
export function useThemeOnPage(theme: Theme): { dark: boolean } {
  const system = useMedia("(prefers-color-scheme: dark)");
  const dark = theme === "auto" ? system : theme === "dark";
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    // The bar of the phone above the page goes on in the colour of the page.
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", getComputedStyle(document.body).backgroundColor);
  }, [dark]);
  return { dark };
}

type OpenDialog = DialogSpec & { id: number; done: (values: Record<string, unknown> | null) => void };

export function ShellProvider({ children }: { children: ReactNode }) {
  const appearance = useAppearanceSettings().data;
  const save = useSaveAppearance().mutate;
  const narrow = useMedia(NARROW);
  const phone = useMedia("(max-width: 720px)");
  const touch = useMedia("(hover: none) and (pointer: coarse)");
  const [drafts] = useState(() => new DraftStore());
  const [menu, setMenu] = useState<(MenuSpec & { id: number }) | null>(null);
  const [dialog, setDialog] = useState<OpenDialog | null>(null);
  const [searching, setSearching] = useState(false);
  const [message, setMessage] = useState("");
  const [leftOpen, setLeftOpen] = useState(() => localStorage.getItem(LEFT_KEY) !== "closed");
  const [leftOver, setLeftOver] = useState(false);
  const [paneOpen, setPaneOpen] = useState(() => !narrow || paneStep.here() || namesPane());
  const count = useRef(0);

  const theme = appearance?.theme ?? savedTheme();
  const movement = appearance?.movement ?? true;
  const { dark } = useThemeOnPage(theme);
  useEffect(() => {
    if (appearance) localStorage.setItem(THEME_KEY, appearance.theme);
  }, [appearance]);
  useLayoutEffect(() => {
    document.documentElement.classList.toggle("still", !movement);
  }, [movement]);

  useEffect(() => {
    if (!message) return;
    const timer = window.setTimeout(() => setMessage(""), 2600);
    return () => window.clearTimeout(timer);
  }, [message]);

  // What covers the page is put away when the owner goes somewhere else.
  const asked = useRef<OpenDialog | null>(null);
  useEffect(() => {
    asked.current = dialog;
  }, [dialog]);
  // Closed by the owner, it stays closed also where the address left behind names it.
  const closing = useRef(false);
  useEffect(() => {
    const covers = () => window.matchMedia?.(NARROW).matches;
    const onMove = () => {
      setLeftOver(false);
      asked.current?.done(null);
      setDialog(null);
      const named = (paneStep.here() || namesPane()) && !closing.current;
      if (covers()) setPaneOpen(named);
      else if (namesPane()) setPaneOpen(true);
    };
    const onStep = () => {
      if (covers()) setPaneOpen(paneStep.here());
      // The `hashchange` of the same step comes after this.
      window.setTimeout(() => (closing.current = false), 50);
    };
    window.addEventListener("hashchange", onMove);
    window.addEventListener("popstate", onStep);
    return () => {
      window.removeEventListener("hashchange", onMove);
      window.removeEventListener("popstate", onStep);
    };
  }, []);
  const setPane = useCallback((on: boolean) => {
    if (window.matchMedia?.(NARROW).matches) {
      if (on) paneStep.take();
      else if (paneStep.here()) {
        closing.current = true;
        return window.history.back();
      }
    }
    setPaneOpen(on);
  }, []);
  useEffect(() => {
    const onAsked = () => {
      setLeftOver(false);
      setPane(true);
    };
    window.addEventListener(PANE_ASKED, onAsked);
    return () => window.removeEventListener(PANE_ASKED, onAsked);
  }, [setPane]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearching(true);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const closeMenu = useCallback(() => setMenu(null), []);
  const shell = useMemo<Shell>(
    () => ({
      menu: (at, entries, options = {}) => setMenu({ id: ++count.current, at, entries, ...options }),
      ask: (spec) => new Promise((done) => setDialog({ ...spec, id: ++count.current, done })),
      toast: setMessage,
      failed: (error, fallback) => setMessage(reasonOf(error, fallback)),
      search: () => setSearching(true),
      drafts,
      left: {
        open: phone ? leftOver : leftOpen,
        toggle: () => {
          if (phone) return setLeftOver((on) => !on);
          localStorage.setItem(LEFT_KEY, leftOpen ? "closed" : "open");
          setLeftOpen(!leftOpen);
        },
      },
      pane: { open: paneOpen, set: setPane },
      narrow,
      phone,
      touch,
      theme,
      dark,
      setTheme: (next) => save({ theme: next }),
      movement,
      setMovement: (on) => save({ movement: on }),
    }),
    [dark, drafts, leftOpen, leftOver, movement, narrow, paneOpen, phone, save, setPane, theme, touch],
  );

  return (
    <ShellContext.Provider value={shell}>
      {children}
      {menu ? <Menu key={menu.id} {...menu} onClose={closeMenu} /> : null}
      {dialog ? (
        <FieldDialog
          key={dialog.id}
          {...dialog}
          onClose={() => setDialog((now) => (now?.id === dialog.id ? null : now))}
          onDone={dialog.done}
        />
      ) : null}
      {searching ? <SearchDialog onClose={() => setSearching(false)} /> : null}
      <div id="toast" className={message ? "on" : undefined} role="status">
        {message}
      </div>
    </ShellContext.Provider>
  );
}
