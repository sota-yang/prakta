import { useState } from "react";
import { Icon } from "../icons";

export interface FileNode {
  name: string;
  type: string;
  path?: string | null;
  children?: FileNode[] | null;
}

/** `a/b.md`, `c.md` as a tree: the files of a folder in the order they come, then its folders. */
export function treeOf(paths: readonly string[], above = ""): FileNode[] {
  const folders = new Map<string, string[]>();
  const files: FileNode[] = [];
  for (const path of paths) {
    const [name = "", rest] = path.split(/\/(.*)/s);
    if (rest === undefined) files.push({ name, type: "file", path: above + name });
    else folders.set(name, [...(folders.get(name) ?? []), rest]);
  }
  return [...files, ...[...folders].map(([name, inside]) => ({ name, type: "dir", children: treeOf(inside, `${above}${name}/`) }))];
}

/** Files to pick one from. */
export function FileTree({
  nodes,
  current,
  unfolded = false,
  onOpen,
}: {
  nodes: readonly FileNode[];
  /** The path of the one that is open. */
  current?: string;
  /** Folders start open. */
  unfolded?: boolean;
  onOpen: (path: string) => void;
}) {
  const [turned, setTurned] = useState<ReadonlySet<string>>(new Set());
  const toggle = (name: string) => {
    const next = new Set(turned);
    if (!next.delete(name)) next.add(name);
    setTurned(next);
  };
  return (
    <ul className="files">
      {nodes.map((n) => {
        if (n.type === "file") {
          const path = n.path ?? n.name;
          return (
            <li key={n.name}>
              <button type="button" aria-current={path === current || undefined} onClick={() => onOpen(path)}>
                <Icon name="doc" />
                <span className="el">{n.name}</span>
              </button>
            </li>
          );
        }
        const open = turned.has(n.name) !== unfolded;
        return (
          <li key={n.name}>
            <button type="button" aria-expanded={open} onClick={() => toggle(n.name)}>
              <Icon name="chev" />
              <span className="el">{n.name}</span>
            </button>
            {open && n.children ? <FileTree nodes={n.children} current={current} unfolded={unfolded} onOpen={onOpen} /> : null}
          </li>
        );
      })}
    </ul>
  );
}
