import { ApiError } from "../api/client";
import type { ProjectCreate } from "../api/types";

type AddTarget =
  | { kind: "path" | "clone" | "new"; name: string; body: Omit<ProjectCreate, "machine_id"> }
  | { kind: "bad"; why: string };

const URL_RE = /^(https?:\/\/|ssh:\/\/|git:\/\/|git@)|\.git\/?$/;
const PATH_RE = /^(\/|~|\.{1,2}\/)/;
const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

const lastPart = (s: string) => s.replace(/\/+$/, "").split("/").pop() ?? "";

/** What the one input means: an existing checkout, a repository to clone, or a new name. */
export function parseTarget(raw: string): AddTarget | null {
  const text = raw.trim();
  if (!text) return null;
  if (URL_RE.test(text)) {
    const name = (lastPart(text).split(":").pop() ?? "").replace(/\.git$/, "") || "project";
    return { kind: "clone", name, body: { id: name, remote_url: text } };
  }
  if (PATH_RE.test(text)) {
    const name = lastPart(text);
    if (!name || name === "~" || name === "." || name === "..") return { kind: "bad", why: "请填写仓库根目录" };
    return { kind: "path", name, body: { id: name, path: text } };
  }
  if (NAME_RE.test(text)) return { kind: "new", name: text, body: { id: text } };
  return { kind: "bad", why: "路径以 / 或 ~ 开头；项目名称只能包含字母、数字、点、横线和下划线" };
}

/** What adding would do, before it is done. */
export function targetHint(target: AddTarget | null, text: string, root: string): string {
  if (!target) return "填写仓库路径、Git 地址，或新项目的名称";
  switch (target.kind) {
    case "bad":
      return target.why;
    case "path":
      return `使用现有目录 ${text.trim()}`;
    case "clone":
      return `克隆到 ${root}/${target.name}`;
    case "new":
      return `新建空仓库 ${root}/${target.name}`;
  }
}

/** A refusal of `POST /api/projects` in words. */
export function projectError(e: unknown): string {
  if (!(e instanceof ApiError)) return "添加失败，请重试";
  if (e.code === "machine_offline" || e.status === 503) return "机器离线";
  if (e.code === "conflict") return "目录非空，或项目已添加";
  if (/does not exist/.test(e.message)) return "目录不存在";
  if (/not a git repository/.test(e.message)) return "目录不是 Git 仓库";
  if (/needs a name/.test(e.message)) return "请填写项目名称";
  if (e.code === "git_failed") return `Git 操作失败：${e.message}`;
  return e.code === "not_found" ? "机器不存在" : `添加失败：${e.message}`;
}
