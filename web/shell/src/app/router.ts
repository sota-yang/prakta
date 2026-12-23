// URL hash <-> view key. A view key names one centre tab; query params after
// `?` carry the transient state a deep link can restore (pane tab, split,
// open menu, palette query...). Keys are stable strings so tabs can be keyed.

export type ViewKey = string;

export interface Location {
  key: ViewKey;
  params: URLSearchParams;
}

/** A new conversation starts on home; `new` alone is 添加项目 (`?mode=project`). */
export function viewFor(key: ViewKey, params?: URLSearchParams): ViewKey {
  return key === "new" && params?.get("mode") !== "project" ? "home" : key;
}

/** `#/s/w502?pane=files` -> { key: "s:w502", params: pane=files }. */
export function parseHash(hash: string): Location {
  const raw = hash.replace(/^#\/?/, "");
  const qi = raw.indexOf("?");
  const path = qi >= 0 ? raw.slice(0, qi) : raw;
  const params = new URLSearchParams(qi >= 0 ? raw.slice(qi + 1) : "");
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
  return { key: viewFor(keyFromParts(parts, params), params), params };
}

function keyFromParts(parts: string[], params: URLSearchParams): ViewKey {
  const [head, ...rest] = parts;
  if (!head) return "home";
  switch (head) {
    case "s":
      return rest[0] ? `s:${rest[0]}` : "home";
    case "trace":
      return rest[0] ? `trace:${rest[0]}` : "home";
    case "editbot":
      return rest[0] ? `editbot:${rest[0]}` : "newbot";
    case "newsched":
    case "editsched":
      return rest[0] ? `${head}:${rest[0]}` : "home";
    case "diff":
      // `#/diff/<session>` is every change; `#/diff/<session>/<path...>` one file's.
      if (!rest[0]) return "home";
      return rest.length >= 2 ? `diff:${rest[0]}:${rest.slice(1).join("/")}` : `diff:${rest[0]}`;
    case "file":
      return rest.length >= 2 ? `file:${rest[0]}:${rest.slice(1).join("/")}` : "home";
    case "wf":
      // Workspace-scoped file: `#/wf/<project>/<branch>/<path...>`.
      return rest.length >= 3 ? `wf:${rest[0]}:${rest[1]}:${rest.slice(2).join("/")}` : "home";
    case "wd":
      // Workspace-scoped diff: `#/wd/<project>/<branch>[/<path...>]`.
      return rest.length >= 2 ? `wd:${rest[0]}:${rest[1]}${rest.length > 2 ? `:${rest.slice(2).join("/")}` : ""}` : "home";
    case "doc":
      // `#/doc/<agentId>/<fileId...>`; fileId may contain slashes
      // (`memory/x.md` or a path under the agent directory).
      return rest.length >= 2 ? `doc:${rest[0]}:${rest.slice(1).join("/")}` : "home";
    case "skill":
      return rest.length >= 1 ? `skill:${rest.join("/")}` : "home";
    // Settings and plugins are singleton centre tabs; their sub-page and
    // selection live in query params so switching pages reuses the tab.
    case "plug":
      if (rest[0] === "market") params.set("view", "market");
      else if (rest[0]) params.set("id", rest[0]);
      if (rest[0] === "market" && rest[1]) params.set("id", rest[1]);
      return "plug";
    case "set":
      if (rest[0]) params.set("page", rest[0]);
      return "set";
    case "p":
      // `#/p/<wt|agent>/<id>/<tab>`: a right-pane tab shown in the centre.
      return rest.length >= 3 ? `p:${rest[0]}:${rest[1]}:${rest.slice(2).join("/")}` : "home";
    case "w":
      // `#/w/<project>/<branch...>`: a branch may contain `/` (encoded as
      // %2F or split across segments); the whole tail is the branch name.
      return rest.length >= 2 ? `w:${rest[0]}:${rest.slice(1).join("/")}` : "home";
    default:
      return head;
  }
}

/** The inverse of `parseHash` for the key part. */
export function hashFor(key: ViewKey, params?: URLSearchParams): string {
  const q = params && [...params.keys()].length ? `?${params.toString()}` : "";
  const enc = encodeURIComponent;
  const [kind, ...rest] = key.split(":");
  const tail = rest.join(":");
  let path: string;
  switch (kind) {
    case "home":
      path = "";
      break;
    case "s":
    case "trace":
    case "editbot":
    case "newsched":
    case "editsched":
      path = `${kind}/${enc(tail)}`;
      break;
    case "diff":
    case "file": {
      const [sid, ...p] = rest;
      const file = p.join(":");
      path = `${kind}/${enc(sid ?? "")}${file ? `/${file.split("/").map(enc).join("/")}` : ""}`;
      break;
    }
    case "wf":
    case "wd": {
      const [projectId, branch, ...p] = rest;
      const file = p.join(":");
      path = `${kind}/${enc(projectId ?? "")}/${enc(branch ?? "")}${
        file ? `/${file.split("/").map(enc).join("/")}` : ""
      }`;
      break;
    }
    case "doc":
      path = `doc/${rest.map(enc).join("/")}`;
      break;
    case "skill":
    case "plug":
    case "set":
      path = tail ? `${kind}/${tail}` : kind!;
      break;
    case "p":
      path = `p/${rest.map(enc).join("/")}`;
      break;
    case "w": {
      // The branch tail may hold `/`; encoding the whole segment turns it
      // into %2F, which parseHash decodes back to one branch name.
      const [projectId, ...branch] = rest;
      path = `w/${enc(projectId ?? "")}/${enc(branch.join(":"))}`;
      break;
    }
    default:
      path = key;
  }
  return `#/${path}${q}`;
}

/** View key for a branch workspace: `w:<projectId>:<branchName>`. */
export function workspaceKey(projectId: string, branch: string): ViewKey {
  return `w:${projectId}:${branch}`;
}

/** View key for one workspace file: `wf:<projectId>:<branch>:<path>`. */
export function workspaceFileKey(projectId: string, branch: string, path: string): ViewKey {
  return `wf:${projectId}:${branch}:${path}`;
}

/** View key for a workspace diff (all changes, or one file): `wd:<p>:<b>[:<path>]`. */
export function workspaceDiffKey(projectId: string, branch: string, path?: string): ViewKey {
  return path ? `wd:${projectId}:${branch}:${path}` : `wd:${projectId}:${branch}`;
}

export interface WorkspaceRef {
  projectId: string;
  branch: string;
  /** File path for `wf:` / `wd:` one-file views. */
  path?: string;
  kind: "w" | "wf" | "wd";
}

/** The inverse of `workspaceKey`; null for any non-workspace key. */
export function workspaceRef(key: ViewKey): { projectId: string; branch: string } | null {
  const ref = workspaceRefOf(key);
  return ref ? { projectId: ref.projectId, branch: ref.branch } : null;
}

/** Parse any workspace-family key (`w:`, `wf:`, `wd:`) into its ref. */
export function workspaceRefOf(key: ViewKey): WorkspaceRef | null {
  const m = /^(w|wf|wd):/.exec(key);
  if (!m) return null;
  const kind = m[1] as WorkspaceRef["kind"];
  const body = key.slice(m[0].length);
  if (kind === "w") {
    const parts = body.split(":");
    const projectId = parts[0];
    const branch = parts.slice(1).join(":");
    if (!projectId || !branch) return null;
    return { projectId, branch, kind };
  }
  // Branch names never contain ":"; the tail is the file path (may hold ":").
  const firstColon = body.indexOf(":");
  const secondColon = body.indexOf(":", firstColon + 1);
  if (firstColon < 0 || secondColon < 0) {
    // `wd:<project>:<branch>` (no file) is valid; `wf:` always needs a path.
    if (kind === "wd" && firstColon >= 0) {
      const projectId = body.slice(0, firstColon);
      const branch = body.slice(firstColon + 1);
      if (projectId && branch) return { projectId, branch, kind };
    }
    return null;
  }
  const projectId = body.slice(0, firstColon);
  const branch = body.slice(firstColon + 1, secondColon);
  const path = body.slice(secondColon + 1);
  if (!projectId || !branch || (kind === "wf" && !path)) return null;
  return { projectId, branch, path: path || undefined, kind };
}

/** Reserved route branch of the owner's own checkout (the tree's `@base` row). */
export const BASE_WORKSPACE = "@base";
const GONE_PREFIX = "@gone/";

interface WorkspaceRowLike {
  name: string;
  main_checkout?: boolean | null;
  workspace_gone?: boolean | null;
  live_branch?: string | null;
  session?: unknown;
}

/** True for the route branch of a deleted workspace incarnation. */
export function isGoneWorkspace(branch: string): boolean {
  return branch.startsWith(GONE_PREFIX);
}

/** Tab title of a workspace route branch. */
export function workspaceTitle(branch: string): string {
  return isGoneWorkspace(branch) ? `${branch.slice(GONE_PREFIX.length)}（已删除）` : branch;
}

/**
 * Route branch of a tree row. A deleted incarnation keeps its display name
 * but routes as `@gone/<name>` (the server's row id and older-runs key), so
 * it never resolves to or from the live branch that reuses the name.
 */
export function workspaceRouteBranch(row: WorkspaceRowLike): string {
  return row.workspace_gone ? `${GONE_PREFIX}${row.name}` : row.name;
}

/** The tree row a workspace route branch names, if any. */
export function findWorkspaceRow<T extends WorkspaceRowLike>(
  branches: readonly T[],
  branch: string,
): T | undefined {
  if (isGoneWorkspace(branch)) {
    const name = branch.slice(GONE_PREFIX.length);
    return branches.find((b) => b.workspace_gone && b.name === name);
  }
  const live = branches.filter((b) => !b.workspace_gone && b.name === branch);
  // The same name can appear twice while a new worker attaches; prefer the
  // row that already has a session.
  return live.find((b) => b.session) ?? live[0];
}

/**
 * Where a pre-`@base` link (`w:<p>:main`) belongs: the base checkout's route
 * branch when no live row owns the name and it is the checkout's current
 * branch or the project's default; otherwise null (no redirect).
 */
export function legacyBaseBranch(
  project: { project: { default_branch?: string | null }; branches: readonly WorkspaceRowLike[] },
  branch: string,
): string | null {
  if (branch === BASE_WORKSPACE || isGoneWorkspace(branch)) return null;
  if (project.branches.some((b) => !b.workspace_gone && b.name === branch)) return null;
  const base = project.branches.find((b) => b.main_checkout && !b.workspace_gone);
  if (!base) return null;
  return branch === base.live_branch || branch === project.project.default_branch
    ? workspaceRouteBranch(base)
    : null;
}
