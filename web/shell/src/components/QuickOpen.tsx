import { useMemo } from "react";
import { Palette, type PaletteItem } from "./Palette";
import { Icon } from "../icons";
import { useBranchFilesTree } from "../api/queries";
import type { FileTreeResponse } from "../api/types";
import { useShell } from "../app/shellContext";
import { workspaceFileKey } from "../app/router";

type TreeNode = FileTreeResponse["tree"][number];

function flatten(nodes: TreeNode[], out: Array<{ path: string; name: string }> = []) {
  for (const n of nodes) {
    if (n.type === "file" && n.path) out.push({ path: n.path, name: n.name });
    if (n.children) flatten(n.children, out);
  }
  return out;
}

/** Files of one branch worktree by name: Ctrl/Cmd+P opens one, `onPick` takes it instead. */
export function QuickOpen({
  projectId,
  branch,
  onPick,
  onClose,
}: {
  projectId: string;
  branch: string;
  onPick?: (path: string) => void;
  onClose: () => void;
}) {
  const shell = useShell();
  const { data } = useBranchFilesTree(projectId, branch);
  const files = useMemo(() => (data ? flatten(data.tree) : []), [data]);
  const items: PaletteItem[] = files.map((f) => ({
    id: f.path,
    group: "文件",
    icon: <Icon name="doc" />,
    label: f.name,
    mono: true,
    right: f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : undefined,
    hay: f.path.toLowerCase(),
    top: true,
    onPick: () =>
      onPick ? onPick(f.path) : shell.go(workspaceFileKey(projectId, branch, f.path), undefined, { preview: true }),
  }));
  return <Palette items={items} initialQuery="" onClose={onClose} />;
}
