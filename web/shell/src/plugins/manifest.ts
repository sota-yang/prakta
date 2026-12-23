import type { Field } from "../ui/fields";

/** What a plugin says about itself (`schemas/plugin.schema.json`), as far as pages draw it. */
export interface Manifest {
  name: string;
  title?: string;
  description?: string;
  icon?: string;
  examples?: string[];
  abilities?: string[];
  limits?: string[];
  settings?: Array<Field & { scope?: "plugin" | "bot"; advanced?: boolean }>;
  secrets?: Array<{ key: string; title: string; description?: string; required?: boolean; advanced?: boolean }>;
  actions?: Array<{ name: string; title: string; by?: Array<"owner" | "bot">; ask?: boolean }>;
  events?: Array<{ name: string; title: string; description?: string }>;
  views?: Array<{ name: string; title: string; places?: ViewPlace[] }>;
  brings?: {
    workers?: unknown[];
    channels?: unknown[];
    models?: unknown[];
    skills?: string[];
    openers?: Array<{ name: string; title: string; extensions: string[] }>;
  };
}

type ViewPlace = "home" | "page" | "side";

export const PLACES: Record<ViewPlace, string> = { page: "左边栏", home: "「今天」页", side: "对话右边" };

const LISTS = ["settings", "secrets", "actions", "events", "views"] as const;
const FIELD_TYPES = ["string", "text", "number", "boolean", "choice", "time", "list", "bot", "project", "machine", "model", "chat"];

/** Reads what stands in the workshop's box: a manifest pages can draw, or what is wrong with it. */
export function readManifest(text: string): { manifest: Manifest } | { problem: string } {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return { problem: "格式不对，检查逗号、引号和括号" };
  }
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return { problem: "最外面要是一对大括号" };
  const manifest = raw as Record<string, unknown>;
  if (typeof manifest.name !== "string" || !/^[a-z0-9][a-z0-9_-]*$/.test(manifest.name)) {
    return { problem: "name 要用小写英文、数字、- 和 _" };
  }
  for (const list of LISTS) {
    const items = manifest[list];
    if (items === undefined) continue;
    if (!Array.isArray(items)) return { problem: `${list} 要写成一个列表` };
    for (const item of items as Array<Record<string, unknown> | null>) {
      const id = item?.[list === "settings" || list === "secrets" ? "key" : "name"];
      if (typeof id !== "string" || typeof item?.title !== "string") {
        return { problem: `${list} 里每一条都要有${list === "settings" || list === "secrets" ? " key " : " name "}和 title` };
      }
      if (list === "settings" && !FIELD_TYPES.includes(String(item.type))) return { problem: `${id} 的 type 不认识` };
      if (item.type === "choice" && !Array.isArray(item.options)) return { problem: `${id} 要写 options` };
    }
  }
  const brings = manifest.brings;
  if (brings !== undefined && (!brings || typeof brings !== "object" || Array.isArray(brings))) return { problem: "brings 要是一对大括号" };
  return { manifest: raw as Manifest };
}
