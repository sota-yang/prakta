import { useEffect, useRef, useState } from "react";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal as XTerm, type ITheme } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { useLive } from "../api/LiveProvider";
import { PaneHead } from "../frame/Page";
import { go, path } from "../frame/route";
import { Button } from "../ui/controls";
import type { Project } from "../api/types";
import { BranchPick } from "./BranchPick";

// Hex, not the theme's oklch tokens: xterm parses its colours itself. The
// background stays transparent so the pane's own shows through.
const LIGHT: ITheme = {
  background: "rgba(0,0,0,0)",
  foreground: "#25272c",
  cursor: "#25272c",
  cursorAccent: "#f1f2f4",
  selectionBackground: "rgba(64,86,150,0.22)",
  black: "#25272c",
  red: "#b42e2e",
  green: "#1d7a46",
  yellow: "#8a5a00",
  blue: "#2c55a8",
  magenta: "#8a3ea8",
  cyan: "#0f6f7a",
  white: "#6b6f78",
  brightBlack: "#5d616a",
  brightRed: "#c94040",
  brightGreen: "#268a53",
  brightYellow: "#9c6a0a",
  brightBlue: "#3a66bd",
  brightMagenta: "#9c4fbb",
  brightCyan: "#16808c",
  brightWhite: "#8a8e96",
};

const DARK: ITheme = {
  background: "rgba(0,0,0,0)",
  foreground: "#e4e5e8",
  cursor: "#e4e5e8",
  cursorAccent: "#16171a",
  selectionBackground: "rgba(140,160,220,0.28)",
  black: "#3a3d44",
  red: "#ef7a6f",
  green: "#6fcf97",
  yellow: "#e7c170",
  blue: "#7aa6f0",
  magenta: "#c79bf0",
  cyan: "#6cc9d4",
  white: "#d5d7db",
  brightBlack: "#6b6f78",
  brightRed: "#f49a91",
  brightGreen: "#8fdcae",
  brightYellow: "#f0d08f",
  brightBlue: "#9bbcf4",
  brightMagenta: "#d6b4f4",
  brightCyan: "#8dd7df",
  brightWhite: "#f4f5f7",
};

const FONT = '"Geist Mono", ui-monospace, "SF Mono", Menlo, Consolas, "Noto Sans Mono CJK SC", monospace';

type TermState =
  | { kind: "opening" }
  | { kind: "open" }
  | { kind: "exit"; code: number; reason?: string; opened: boolean };

function exitText(s: Extract<TermState, { kind: "exit" }>): string {
  if (!s.reason) return `终端退出了（${s.code}）`;
  return s.opened ? `终端断开了：${s.reason}` : `没能打开终端：${s.reason}`;
}

function themeOf(el: Element): ITheme {
  return el.closest("[data-theme]")?.getAttribute("data-theme") === "dark" ? DARK : LIGHT;
}

export function TerminalPane({ project, branch }: { project: Project; branch: string }) {
  return (
    <>
      <PaneHead title="终端">
        <BranchPick
          project={project}
          branch={branch}
          onPick={(b) => go(`${path("r", project.id, "terminal")}?branch=${encodeURIComponent(b)}`, { replace: true })}
        />
      </PaneHead>
      <BranchTerminal topic={`terminal:branch:${project.id}/${branch}`} />
    </>
  );
}

/**
 * A shell in a branch's folder, over a `terminal:` topic. Holding the topic
 * keeps the server's PTY attached; on every `open` frame (first attach, a
 * reconnect) the server replays the kept scrollback, so the screen is reset
 * first.
 */
export function BranchTerminal({ topic }: { topic: string }) {
  const live = useLive();
  const host = useRef<HTMLDivElement | null>(null);
  const [state, setState] = useState<TermState>({ kind: "opening" });
  const [round, setRound] = useState(0);

  useEffect(() => {
    const el = host.current;
    if (!live || !el) return;
    let opened = false;
    const term = new XTerm({
      fontFamily: FONT,
      fontSize: 12.5,
      lineHeight: 1.2,
      cursorBlink: true,
      scrollback: 5000,
      allowTransparency: true,
      theme: themeOf(el),
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(el);
    const refit = () => {
      try {
        fit.fit();
      } catch {
        /* not laid out yet (hidden tab) */
      }
    };
    const off = live.onTerminal(topic, (f) => {
      if (f.op === "open") {
        term.reset();
        refit();
        live.send({ op: "resize", topic, cols: term.cols, rows: term.rows });
        opened = true;
        setState({ kind: "open" });
        term.focus();
      } else if (f.op === "output") {
        term.write(f.data);
      } else {
        setState({ kind: "exit", code: f.code, reason: f.reason, opened });
      }
    });
    const release = live.retain(topic);
    const typed = term.onData((data) => live.send({ op: "input", topic, data }));
    const resized = term.onResize(({ cols, rows }) => live.send({ op: "resize", topic, cols, rows }));
    const sized = new ResizeObserver(refit);
    sized.observe(el);
    const themed = new MutationObserver(() => {
      term.options.theme = themeOf(el);
    });
    const themeRoot = el.closest("[data-theme]");
    if (themeRoot) themed.observe(themeRoot, { attributes: true, attributeFilter: ["data-theme"] });
    void document.fonts?.ready.then(refit);
    refit();
    return () => {
      sized.disconnect();
      themed.disconnect();
      typed.dispose();
      resized.dispose();
      off();
      release();
      term.dispose();
    };
  }, [live, topic, round]);

  return (
    <div className="bterm" data-state={state.kind}>
      <div className="bterm-host" ref={host} />
      {state.kind === "opening" ? <div className="bterm-note">正在打开终端</div> : null}
      {state.kind === "exit" ? (
        <div className="bterm-note">
          <span>{exitText(state)}</span>
          <Button
            onClick={() => {
              setState({ kind: "opening" });
              setRound((n) => n + 1);
            }}
          >
            重新打开
          </Button>
        </div>
      ) : null}
    </div>
  );
}
