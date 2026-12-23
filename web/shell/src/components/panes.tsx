import { useState, type ReactNode } from "react";
import { Icon } from "../icons";
import type { DiffFile, Preview, Shape, ShapeDiffFile, ShapeFileNode, ShapeRows } from "../api/types";
import { GhostButton, IconButton } from "./controls";
import { DiffLines } from "./DiffLines";
import { Markdown } from "./Markdown";

/** A branch's changed files in the right pane (`.plist`): each opens its diff in the middle. */
export function DiffList({
  files,
  onOpenFile,
  onOpenAll,
}: {
  files: ShapeDiffFile[];
  onOpenFile: (path: string) => void;
  onOpenAll: () => void;
}) {
  if (!files.length) return <div className="empty">暂无改动</div>;
  return (
    <div className="plist">
      {files.map((f) => (
        <div
          key={f.path}
          className="n"
          role="button"
          tabIndex={0}
          onClick={() => onOpenFile(f.path)}
          onKeyDown={(e) => e.key === "Enter" && onOpenFile(f.path)}
        >
          <Icon name="doc" />
          <span className="fn mono">{f.path}</span>
          <span className="add">+{f.additions ?? 0}</span>
          {f.deletions ? <span className="del">−{f.deletions}</span> : null}
        </div>
      ))}
      <GhostButton icon="diff" onClick={onOpenAll}>
        在中间看全部改动
      </GhostButton>
    </div>
  );
}

const MARK = { new: "新加", modified: "改过", deleted: "删了" } as const;

/** Dirs holding a marked file, so what changed shows without unfolding. */
function changedDirs(nodes: ShapeFileNode[], out = new Set<string>()): Set<string> {
  for (const n of nodes) {
    if (!n.is_dir || !n.children) continue;
    const before = out.size;
    changedDirs(n.children, out);
    if (out.size > before || n.children.some((c) => !c.is_dir && c.mark)) out.add(n.path);
  }
  return out;
}

/** A worktree's files in the right pane (`.plist.ptree`): folders fold, files open in the middle. */
export function FileTree({
  root,
  nodes,
  selectedPath,
  onOpenFile,
  onOpenFilePinned,
}: {
  root?: string;
  nodes: ShapeFileNode[];
  selectedPath?: string;
  onOpenFile: (path: string) => void;
  /** Double-click: open pinned rather than as a replaceable preview. */
  onOpenFilePinned?: (path: string) => void;
}) {
  const [open, setOpen] = useState<Set<string>>(() => changedDirs(nodes));
  const toggle = (path: string) =>
    setOpen((o) => {
      const next = new Set(o);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  const rows: ReactNode[] = [];
  const walk = (list: ShapeFileNode[], depth: number) => {
    for (const n of list) {
      // Files sit under their folder's name, past its twisty.
      const pad = { paddingLeft: (n.is_dir ? 8 : 26) + depth * 14 };
      const mark = n.mark ? <span className={`mk ${n.mark}`}>{MARK[n.mark]}</span> : null;
      if (n.is_dir) {
        const unfolded = open.has(n.path);
        rows.push(
          <div
            key={n.path}
            className={`n dir${unfolded ? " open" : ""}`}
            role="button"
            tabIndex={0}
            aria-expanded={unfolded}
            style={pad}
            onClick={() => toggle(n.path)}
            onKeyDown={(e) => e.key === "Enter" && toggle(n.path)}
          >
            <Icon name="chev" className="tw" />
            <Icon name="folder" />
            <span className="fn">{n.name}</span>
          </div>,
        );
        if (unfolded && n.children) walk(n.children, depth + 1);
      } else {
        rows.push(
          <div
            key={n.path}
            className={`n${selectedPath === n.path ? " on" : ""}${n.mark === "deleted" ? " gone" : ""}`}
            role="button"
            tabIndex={0}
            style={pad}
            onClick={() => onOpenFile(n.path)}
            onDoubleClick={() => onOpenFilePinned?.(n.path)}
            onKeyDown={(e) => e.key === "Enter" && onOpenFile(n.path)}
          >
            <Icon name="doc" />
            <span className="fn">{n.name}</span>
            {mark}
          </div>,
        );
      }
    }
  };
  walk(nodes, 0);
  return (
    <div className="plist ptree">
      {root ? <div className="ppath mono">{root}</div> : null}
      {rows.length ? rows : <div className="empty">暂无文件</div>}
    </div>
  );
}

/** A `rows` shape in the right pane (`.pad.prp`); a row with a link opens it. */
export function RowsView({ shape, onHref }: { shape: ShapeRows; onHref: (href: string) => void }) {
  return (
    <div className="pad prp">
      {shape.title ? <h3>{shape.title}</h3> : null}
      {shape.rows.length ? null : shape.title ? null : <div className="empty">暂无</div>}
      {shape.rows.map((r, i) => {
        const go = r.href ? () => onHref(r.href!) : undefined;
        return (
          <div
            key={i}
            className={`chk${go ? " link" : ""}`}
            role={go ? "button" : undefined}
            tabIndex={go ? 0 : undefined}
            onClick={go}
            onKeyDown={go ? (e) => e.key === "Enter" && go() : undefined}
          >
            <span className="tx">
              {r.text}
              {r.sub ? <small>{r.sub}</small> : null}
            </span>
            {r.aside ? <span className="r">{r.aside}</span> : null}
          </div>
        );
      })}
    </div>
  );
}

/**
 * One plugin panel's data in the right pane. Diffs and files open in the
 * middle through the callbacks; links go through `onHref`.
 */
export function ShapeView({
  shape,
  selectedPath,
  onOpenDiff,
  onOpenFile,
  onHref,
}: {
  shape: Shape;
  selectedPath?: string;
  onOpenDiff: (path?: string) => void;
  onOpenFile: (path: string) => void;
  onHref: (href: string) => void;
}) {
  switch (shape.type) {
    case "rows":
      return <RowsView shape={shape} onHref={onHref} />;
    case "number":
      return (
        <div className="pad pnum">
          <b>{shape.value}</b>
          {shape.label ? <span>{shape.label}</span> : null}
          {shape.delta ? <span className="dim">{shape.delta}</span> : null}
        </div>
      );
    case "markdown":
      return (
        <div className="pad pmd">
          <Markdown text={shape.text} />
        </div>
      );
    case "diff":
      return <DiffList files={shape.files} onOpenFile={(path) => onOpenDiff(path)} onOpenAll={() => onOpenDiff()} />;
    case "file_tree":
      return <FileTree root={shape.root} nodes={shape.nodes} selectedPath={selectedPath} onOpenFile={onOpenFile} />;
    case "url":
      return (
        <div className="pad prp">
          <div className="chk link" role="button" tabIndex={0} onClick={() => onHref(shape.url)}
            onKeyDown={(e) => e.key === "Enter" && onHref(shape.url)}>
            <span className="tx">{shape.title || shape.url}</span>
            <Icon name="upright" className="r" />
          </div>
        </div>
      );
    default:
      return null;
  }
}

/** Files with all their changed lines (`.diffs.wide` / `.diff`). */
export function DiffView({ files }: { files: DiffFile[] }) {
  if (!files.length) return <div className="empty">暂无改动</div>;
  return (
    <div className="diffs wide">
      {files.map((f) => (
        <div key={f.path} className="diff">
          <div className="fh2">
            <span className="el">{f.path}</span>
            <span className="add">+{f.added ?? 0}</span>
            {f.removed ? <span className="del">−{f.removed}</span> : null}
          </div>
          <DiffLines file={f} />
        </div>
      ))}
    </div>
  );
}

/** Code view with line numbers (`.code.wide .ln`). */
export function CodeView({
  lines,
  path,
}: {
  lines: Array<[number, string, boolean?]>;
  path?: string;
}) {
  return (
    <div className="code wide">
      {path ? <div className="pth">{path}</div> : null}
      {lines.map(([n, tx, hl], i) => (
        <div key={i} className={`ln${hl ? " hl" : ""}`}>
          <i>{n}</i>
          {tx}
        </div>
      ))}
    </div>
  );
}

/**
 * The local dev-server page the worker printed, framed at the panel's width or
 * a phone's. Its history is the page's own (another origin), so the bar offers
 * reload and open-in-a-new-tab only.
 */
export function BrowserPanel({ preview }: { preview?: Preview | null }) {
  const [loads, setLoads] = useState(0);
  const [phone, setPhone] = useState(false);
  const url = preview?.url;
  if (!url) {
    return (
      <div className="bro">
        <div className="empty">
          还没有能预览的网页。
          <br />
          开发服务器启动后，页面会在这里打开。
        </div>
      </div>
    );
  }
  return (
    <div className="bro">
      <div className="bro-bar">
        <IconButton icon="refresh" label="重新加载" onClick={() => setLoads((n) => n + 1)} />
        <span className="bro-url" title={url}>
          {url.replace(/^https?:\/\//, "")}
        </span>
        <IconButton icon="desktop" label="电脑宽度" active={!phone} aria-pressed={!phone} onClick={() => setPhone(false)} />
        <IconButton icon="phone" label="手机宽度" active={phone} aria-pressed={phone} onClick={() => setPhone(true)} />
        <IconButton icon="upright" label="在新标签页打开" onClick={() => window.open(url, "_blank", "noopener,noreferrer")} />
      </div>
      {preview.status === "stopped" ? <div className="bro-note">开发服务器可能已经停了，页面不一定打得开。</div> : null}
      <div className={`bro-view${phone ? " phone" : ""}`}>
        <iframe
          key={loads}
          className="bro-page"
          title={preview.title ?? url}
          src={url}
          sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
          referrerPolicy="no-referrer"
        />
      </div>
    </div>
  );
}
