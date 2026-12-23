import { useCallback } from "react";
import { useRemoveProject } from "../api/projects";
import type { Project } from "../api/types";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import type { MenuAnchor } from "../ui/Menu";

export function useProjectMenu() {
  const shell = useShell();
  const remove = useRemoveProject().mutateAsync;
  return useCallback(
    (project: Pick<Project, "id">, at: MenuAnchor) => {
      const forget = async () => {
        const sure = await shell.ask({
          title: `移除「${project.id}」？`,
          note: "你自己的目录不动，Prakta 给它建的分支目录会删掉。",
          confirm: "移除",
          danger: true,
        });
        if (!sure) return;
        try {
          await remove(project.id);
          go("projects");
        } catch (error) {
          shell.failed(error, "没能移除，可能还有 Worker 在里面干活");
        }
      };
      shell.menu(at, [
        { label: "在里面开一个任务", icon: <Icon name="edit" />, run: () => go(path("r", project.id)) },
        { label: "看文件", icon: <Icon name="doc" />, run: () => go(path("r", project.id, "files")) },
        { label: "打开终端", icon: <Icon name="term" />, run: () => go(path("r", project.id, "terminal")) },
        { label: "分支", icon: <Icon name="branch" />, run: () => go(path("r", project.id, "branches")) },
        "-",
        { label: "移除", icon: <Icon name="close" />, bad: true, run: () => void forget() },
      ]);
    },
    [remove, shell],
  );
}
