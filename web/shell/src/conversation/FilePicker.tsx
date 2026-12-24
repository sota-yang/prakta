import { useMemo, useState } from "react";
import { useBranchFilesTree } from "../api/queries";
import type { FileTreeResponse } from "../api/types";
import { Icon } from "../icons";
import { Dialog } from "../ui/Dialog";

type TreeNode = FileTreeResponse["tree"][number];

function pathsOf(nodes: readonly TreeNode[]): string[] {
  return nodes.flatMap((n) => (n.type === "file" ? [n.path ?? n.name] : n.children ? pathsOf(n.children) : []));
}

const SHOWN = 9;

/** Finds a file of a branch by name. */
export function FilePicker({
  projectId,
  branch,
  onPick,
  onClose,
}: {
  projectId: string;
  branch: string;
  onPick: (path: string) => void;
  onClose: () => void;
}) {
  const { data } = useBranchFilesTree(projectId, branch);
  const paths = useMemo(() => (data ? pathsOf(data.tree) : []), [data]);
  const [q, setQ] = useState("");
  const words = q.trim().toLowerCase();
  const hits = paths.filter((p) => p.toLowerCase().includes(words)).slice(0, SHOWN);
  const pick = (path: string) => {
    onClose();
    onPick(path);
  };
  return (
    <Dialog label="搜索文件" className="pal" onClose={onClose}>
      <input
        value={q}
        placeholder={`在 ${projectId} 中搜索文件`}
        aria-label="搜索文件"
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing && hits[0]) pick(hits[0]);
        }}
      />
      {hits.map((p) => (
        <button key={p} type="button" onClick={() => pick(p)}>
          <Icon name="doc" />
          <span className="x el">{p.split("/").pop()}</span>
          <span className="mut el">{p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : ""}</span>
        </button>
      ))}
      {data && !hits.length ? <p className="none pad">无匹配结果</p> : null}
    </Dialog>
  );
}
