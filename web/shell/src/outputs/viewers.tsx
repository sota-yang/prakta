// One viewer for each kind of output. Each shows it and reports the place the
// owner points at; what is said about a place is the pane's business.
import { useCallback, useEffect, useMemo, useRef, type MouseEvent, type ReactNode } from "react";
import { useOpenedOutput, useOutputText } from "../api/outputs";
import { ApiError } from "../api/client";
import type { OutputVersion } from "../api/types";
import { reasonOf } from "../frame/shell";
import { ShapeView } from "../plugins/ShapeView";
import { Markdown } from "../ui/Markdown";
import type { Note } from "./notes";
import type { Spot } from "./NoteBox";
import { PagesView } from "./PagesView";
import { changedWords, findText, paint } from "./textPlaces";

interface Viewer {
  title: string;
  notes: readonly Note[];
  /** Pointing is on: a click picks a place instead of doing what it does. */
  marking: boolean;
  onSpot: (spot: Spot) => void;
}

/** Words that can be selected to say something about them. */
function SelectableText({ notes, changed, onSpot, children }: Pick<Viewer, "notes" | "onSpot"> & { changed: readonly string[]; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    paint("note", notes.map((n) => findText(root, n.place)));
    paint("changed", notes.length ? [] : changed.map((words) => findText(root, words)));
    return () => {
      paint("note", []);
      paint("changed", []);
    };
  });
  // Read after the click that ends a selection has settled it.
  const pick = () =>
    window.setTimeout(() => {
      const selection = window.getSelection();
      const words = selection?.toString().trim() ?? "";
      if (!words || !selection?.rangeCount || !ref.current?.contains(selection.getRangeAt(0).commonAncestorContainer)) return;
      const range = selection.getRangeAt(0);
      const box = [...range.getClientRects()].at(-1) ?? range.getBoundingClientRect();
      onSpot({ place: words.length > 200 ? `${words.slice(0, 199)}…` : words, x: box.left, y: box.bottom });
    });
  return (
    <div className="doc" ref={ref} onMouseUp={pick} onKeyUp={(e) => e.shiftKey && pick()}>
      {children}
    </div>
  );
}

/** Markdown without the HTML around its words, which nothing here lays out. */
export function withoutHtml(text: string): string {
  return text
    .split(/(^```[\s\S]*?^```|^~~~[\s\S]*?^~~~)/m)
    .map((part, i) =>
      i % 2
        ? part
        : part
            .replace(/<(style|script)\b[^>]*>[\s\S]*?<\/\1>\s*/gi, "")
            .replace(/<!--[\s\S]*?-->\s*/g, "")
            .replace(/<\/?(div|span|section|center|p|font|small|header|footer|main)\b[^>\n]*>/gi, ""),
    )
    .join("");
}

const isMarkdown = (name: string) => /\.(md|markdown|mdx)$/i.test(name);

export function TextViewer({
  outputId,
  version,
  before,
  ...rest
}: Viewer & { outputId: string; version: OutputVersion; before?: OutputVersion }) {
  const text = useOutputText(outputId, version.version, version.url);
  const old = useOutputText(outputId, before?.version ?? 0, before?.url).data;
  const changed = useMemo(() => (old !== undefined && text.data !== undefined ? changedWords(old, text.data) : []), [old, text.data]);
  if (text.isError) return <Unread retry={() => void text.refetch()} />;
  if (text.data === undefined) return <Loading />;
  return (
    <div className="pb docp">
      <SelectableText changed={changed} {...rest}>
        {isMarkdown(version.name) ? <Markdown text={withoutHtml(text.data)} /> : <pre className="plain">{text.data}</pre>}
      </SelectableText>
    </div>
  );
}

interface FromPage {
  ready?: true;
  picked?: { path: string; name: string; left: number; top: number; height: number };
}

/**
 * A page a Bot made. It runs in an origin of its own, where it can reach
 * neither the shell nor its API; it only tells which element was clicked.
 */
export function PageViewer({ title, url, notes, marking, onSpot }: Viewer & { url: string }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const tell = useCallback(() => {
    const marks = notes.flatMap((n) => (n.path ? [n.path] : []));
    frame.current?.contentWindow?.postMessage({ prakta: { pick: marking, marks } }, "*");
  }, [marking, notes]);
  useEffect(tell, [tell]);
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      const own = frame.current;
      if (!own || e.source !== own.contentWindow) return;
      const said = (e.data as { prakta?: FromPage } | null)?.prakta;
      if (said?.ready) tell();
      if (!said?.picked) return;
      const box = own.getBoundingClientRect();
      const { path, name, left, top, height } = said.picked;
      onSpot({ place: String(name), path: String(path), x: box.left + left, y: Math.min(box.top + top + height, box.bottom - 40) });
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [onSpot, tell]);
  return <iframe ref={frame} className="web" title={title} sandbox="allow-scripts allow-forms allow-popups allow-downloads" src={`${url}?comment=1`} />;
}

export function ImageViewer({ title, url, notes, marking, onSpot }: Viewer & { url: string }) {
  const pick = (e: MouseEvent<HTMLImageElement>) => {
    if (!marking) return;
    const box = e.currentTarget.getBoundingClientRect();
    const share = (n: number) => Math.round(n * 100);
    const x = share((e.clientX - box.left) / box.width);
    const y = share((e.clientY - box.top) / box.height);
    onSpot({ place: `从左 ${x}%、从上 ${y}% 的位置`, x: e.clientX, y: e.clientY });
  };
  return (
    <div className="pb pic">
      <span className={marking ? "marking" : undefined}>
        <img src={url} alt={title} onClick={pick} />
        {notes.map((n, i) => {
          const at = /^从左 (\d+)%、从上 (\d+)%/.exec(n.place);
          return at ? <i key={i} style={{ left: `${at[1]}%`, top: `${at[2]}%` }} /> : null;
        })}
      </span>
    </div>
  );
}

/** A file as the plugin for its kind shows it. */
export function OpenedViewer({ outputId, version, notes, marking, onSpot }: Viewer & { outputId: string; version: number }) {
  const opened = useOpenedOutput(outputId, version, true);
  const picked = useMemo(() => new Set(notes.map((n) => n.place)), [notes]);
  if (opened.isError) {
    return (
      <div className="pb">
        <p className="none">没能打开{opened.error instanceof ApiError ? `：${reasonOf(opened.error, "插件出错了")}` : ""}。可以下载下来看。</p>
      </div>
    );
  }
  if (!opened.data) return <Loading />;
  const shape = opened.data;
  if (shape.type === "pages") {
    return (
      <div className="pb stage">
        <PagesView
          shape={shape}
          picked={picked}
          onSpot={
            marking
              ? (place, at) => {
                  const box = at.getBoundingClientRect();
                  onSpot({ place, x: box.left, y: box.bottom });
                }
              : undefined
          }
        />
      </div>
    );
  }
  return (
    <div className="pb docp">
      <SelectableText notes={notes} changed={[]} onSpot={onSpot}>
        <ShapeView shape={shape} />
      </SelectableText>
    </div>
  );
}

function Loading() {
  return (
    <div className="pb">
      <span className="spin" />
    </div>
  );
}

function Unread({ retry }: { retry: () => void }) {
  return (
    <div className="pb">
      <p className="none">
        没取到内容。
        <button type="button" className="tx" onClick={retry}>
          再试一次
        </button>
      </p>
    </div>
  );
}
