import { useMemo, useState } from "react";
import { useSaveSkillFile, useSkillFile, useSkills } from "../api/queries";
import type { Skill } from "../api/types";
import { FileEditor } from "../components/FileEditor";
import { SkillsPage, type SkillTreeEntry } from "../components/Settings";

/**
 * Skills settings page: a disk-like tree grouped by scope directory and the
 * selected file in the shared file editor. Plugin skills are read-only.
 */
export function SkillsPageView({ initialSkill, initialPath }: { initialSkill?: string; initialPath?: string }) {
  const { data } = useSkills();
  const skills = useMemo(() => data?.items ?? [], [data]);

  const [sel, setSel] = useState<{ id: string; path: string }>({
    id: initialSkill ?? "",
    path: initialPath ?? "SKILL.md",
  });
  // The list loads async; until one is picked, show the first skill that can be edited.
  const id = sel.id || skills.find((s) => !s.read_only)?.id || skills[0]?.id || "";
  const path = sel.path || "SKILL.md";
  const [openDirs, setOpenDirs] = useState<Set<string>>(() => new Set());
  // The skill on show starts unfolded (adjusted during render, once it is known).
  const [unfolded, setUnfolded] = useState(false);
  if (!unfolded && id) {
    setUnfolded(true);
    setOpenDirs((prev) => new Set([...prev, id]));
  }
  const tree = useMemo(() => buildTree(skills), [skills]);
  const skill = skills.find((s) => s.id === id);
  const fileQuery = useSkillFile(id || null, path);
  const save = useSaveSkillFile(id, path);
  const readOnly = !!skill?.read_only || fileQuery.data?.editable === false;

  const toggleDir = (key: string) =>
    setOpenDirs((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  return (
    <SkillsPage
      tree={tree}
      openDirs={openDirs}
      onToggleDir={toggleDir}
      onSelectFile={(skillId, p) => setSel({ id: skillId, path: p })}
    >
      {fileQuery.isError ? (
        <div className="empty">无法读取这个文件</div>
      ) : fileQuery.data ? (
        <FileEditor
          key={`${id}/${path}`}
          draftKey={`skill:${id}/${path}`}
          path={path}
          crumb={skill?.dir ? `${skill.dir.replace(/\/?$/, "/")}${path}` : path}
          content={fileQuery.data.content ?? ""}
          readOnly={readOnly || !id}
          onSave={(text) => save.mutateAsync(text)}
        />
      ) : null}
    </SkillsPage>
  );
}

/** Group skills by their scope directory (`skills/`, `agents/<id>/skills/`, `plugins/<p>/skills/`). */
export function buildTree(skills: Skill[]): SkillTreeEntry[] {
  const groups = new Map<string, { dir: string; owner?: string; items: Skill[] }>();
  for (const s of skills) {
    // `dir` may be the skill's own folder (`agents/<id>/skills/<name>`); group by the folder holding it.
    const dir = (s.dir?.endsWith(`/${s.name}`) ? s.dir.slice(0, -s.name.length) : s.dir) || "skills/";
    const g = groups.get(dir) ?? { dir, owner: s.scope_label ?? undefined, items: [] };
    g.items.push(s);
    groups.set(dir, g);
  }
  const out: SkillTreeEntry[] = [];
  for (const g of groups.values()) {
    const scopeKey = `scope-${g.dir}`;
    out.push({ key: scopeKey, kind: "scope", name: g.dir, depth: 0, owner: g.owner });
    for (const s of g.items) {
      out.push({
        key: s.id,
        kind: "skill",
        name: s.name,
        depth: 1,
        skillId: s.id,
        files: (s.files ?? []).map((f) => ({ path: f.path, name: f.path.split("/").pop()!, depth: 2 })),
      });
    }
  }
  return out;
}
