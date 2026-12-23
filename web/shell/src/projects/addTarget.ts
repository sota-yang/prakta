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
  return { kind: "bad", why: "路径以 / 或 ~ 开头；新项目的名字只用字母、数字、点、横线、下划线" };
}

/** What adding would do, before it is done. */
export function targetHint(target: AddTarget | null, text: string, root: string): string {
  if (!target) return "填已有仓库的路径就原地使用，填 git 地址会克隆下来，只填一个名字会新建空仓库";
  switch (target.kind) {
    case "bad":
      return target.why;
    case "path":
      return `原地使用 ${text.trim()}`;
    case "clone":
      return `克隆到 ${root}/${target.name}`;
    case "new":
      return `在 ${root}/${target.name} 新建一个空仓库`;
  }
}

/** A refusal of `POST /api/projects` in words. */
export function projectError(e: unknown): string {
  if (!(e instanceof ApiError)) return "没能添加，请重试";
  if (e.code === "machine_offline" || e.status === 503) return "这台机器没连上，连上后再添加";
  if (e.code === "conflict") return "这个目录已经有东西，或者已经添加过";
  if (/does not exist/.test(e.message)) return "这个目录不存在";
  if (/not a git repository/.test(e.message)) return "这个目录不是 git 仓库";
  if (/needs a name/.test(e.message)) return "给新项目起个名字";
  if (e.code === "git_failed") return `git 没有成功：${e.message}`;
  return e.code === "not_found" ? "找不到这台机器" : `没能添加：${e.message}`;
}
