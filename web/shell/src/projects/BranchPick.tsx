import { useProjectBranches } from "../api/queries";
import type { Project } from "../api/types";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { Pick } from "../ui/controls";

/** Whose files: the project's own folder, or one of its branches. */
export function BranchPick({ project, branch, onPick }: { project: Project; branch: string; onPick: (branch: string) => void }) {
  const shell = useShell();
  const branches = useProjectBranches(project.id).data?.items ?? [];
  const main = project.default_branch || "main";
  const row = (name: string, detail?: string) => ({
    label: name,
    detail,
    icon: <Icon name="branch" />,
    on: name === branch,
    run: () => onPick(name),
  });
  return (
    <Pick
      label="哪个分支"
      onOpen={(at) =>
        shell.menu(
          at,
          [row(main, "你自己的目录"), ...branches.filter((b) => b.name !== main).map((b) => row(b.name, b.title ?? undefined))],
          branches.length > 9 ? { find: "搜分支" } : {},
        )
      }
    >
      <Icon name="branch" />
      <span className="el">{branch}</span>
    </Pick>
  );
}
