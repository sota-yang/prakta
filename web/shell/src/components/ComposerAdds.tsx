import { useState } from "react";
import { useSkills } from "../api/queries";
import { useShell } from "../app/shellContext";
import { Icon } from "../icons";
import { IconButton } from "./controls";
import type { MenuItem } from "./Menu";
import { QuickOpen } from "./QuickOpen";

/**
 * The composer's +: a file of the project or a skill, written into the
 * message as text. Nothing shows when there is nothing to add.
 */
export function ComposerAdds({
  files,
  agentId,
  onInsert,
}: {
  /** The branch whose files can be mentioned. */
  files?: { projectId: string; branch: string } | null;
  /** The assistant whose own skills count besides the shared ones. */
  agentId?: string;
  onInsert: (text: string) => void;
}) {
  const shell = useShell();
  const { data } = useSkills();
  const [picking, setPicking] = useState(false);
  const skills = agentId
    ? (data?.items ?? []).filter((s) => s.scope === "all" || s.scope === "plugin" || s.owner_agent_id === agentId)
    : [];
  if (!files && !skills.length) return null;
  const skillItems: MenuItem[] = skills.map((s) => ({
    icon: <Icon name="skill" />,
    label: s.name,
    detail: s.description ? s.description.split("\n")[0]!.slice(0, 60) : undefined,
    onPick: () => onInsert(`用「${s.name}」技能：`),
  }));
  const open = (el: HTMLElement) =>
    shell.menu(el, [
      ...(files
        ? [{ icon: <Icon name="doc" />, label: "引用项目里的文件", onPick: () => setPicking(true) }, ...(skills.length ? [{ group: "使用技能" }] : [])]
        : [{ group: "使用技能" }]),
      ...skillItems,
    ]);
  return (
    <>
      <IconButton icon="plus" label="添加文件引用或技能" aria-haspopup="menu" onClick={(e) => open(e.currentTarget)} />
      {picking && files ? (
        <QuickOpen
          {...files}
          onPick={(path) => onInsert(`@${path} `)}
          onClose={() => setPicking(false)}
        />
      ) : null}
    </>
  );
}
