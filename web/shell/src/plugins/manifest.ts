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
  setup?: { check?: string; guide?: string };
  brings?: {
    workers?: unknown[];
    channels?: unknown[];
    models?: unknown[];
    skills?: string[];
    openers?: Array<{ name: string; title: string; extensions: string[] }>;
  };
}

type ViewPlace = "home" | "page" | "side";

export const PLACES: Record<ViewPlace, string> = { page: "左侧栏", home: "今天", side: "对话右侧" };

const LISTS = ["settings", "secrets", "actions", "events", "views"] as const;
const BROUGHT = ["workers", "channels", "models", "skills", "openers"] as const;
const FIELD_TYPES = ["string", "text", "number", "boolean", "choice", "time", "list", "bot", "project", "machine", "model", "chat"];

type Part = Record<string, unknown>;
const isPart = (v: unknown): v is Part => !!v && typeof v === "object" && !Array.isArray(v);
const isText = (v: unknown): v is string => typeof v === "string";
const areTexts = (v: unknown): v is string[] => Array.isArray(v) && v.every(isText);
const areOptions = (v: unknown) =>
  Array.isArray(v) && v.length > 0 && v.every((o) => isPart(o) && isText(o.label) && ["string", "number", "boolean"].includes(typeof o.value));

/** The first of `keys` that is there and not what it should be. */
const wrongIn = (part: Part, keys: readonly string[], fits: (v: unknown) => boolean) => keys.find((k) => part[k] !== undefined && !fits(part[k]));

function problemOfItem(list: (typeof LISTS)[number], item: unknown): string {
  const key = list === "settings" || list === "secrets" ? "key" : "name";
  if (!isPart(item) || !isText(item[key]) || !isText(item.title)) return `${list} 里每一条都要有 ${key} 和 title`;
  const id = item[key];
  if (item.description !== undefined && !isText(item.description)) return `${id} 的 description 要是一句话`;
  if (list === "settings" && !FIELD_TYPES.includes(String(item.type))) return `${id} 的 type 不认识`;
  if ((item.type === "choice" || item.options !== undefined) && !areOptions(item.options)) return `${id} 的 options 每一项都要有 value 和 label`;
  if (item.by !== undefined && !(areTexts(item.by) && item.by.length && item.by.every((b) => b === "owner" || b === "bot"))) {
    return `${id} 的 by 写成 ["owner"]、["bot"] 或两个都写`;
  }
  if (item.places !== undefined && !(areTexts(item.places) && item.places.every((p) => p in PLACES))) {
    return `${id} 的 places 要写成一个列表，里面可以有 home、page、side`;
  }
  return "";
}

function problemOf(manifest: Part): string {
  if (!isText(manifest.name) || !/^[a-z0-9][a-z0-9_-]*$/.test(manifest.name)) return "name 要用小写英文、数字、- 和 _";
  const words = wrongIn(manifest, ["title", "description", "icon"], isText);
  if (words) return `${words} 要写成一句话，用引号`;
  const lines = wrongIn(manifest, ["examples", "abilities", "limits"], areTexts);
  if (lines) return `${lines} 要写成一个列表，里面都是句子`;
  const list = wrongIn(manifest, LISTS, Array.isArray);
  if (list) return `${list} 要写成一个列表`;
  for (const name of LISTS) {
    for (const item of (manifest[name] as unknown[] | undefined) ?? []) {
      const problem = problemOfItem(name, item);
      if (problem) return problem;
    }
  }
  const { brings } = manifest;
  if (brings === undefined) return "";
  if (!isPart(brings)) return "brings 要是一对大括号";
  const brought = wrongIn(brings, BROUGHT, Array.isArray);
  if (brought) return `brings 里的 ${brought} 要写成一个列表`;
  if (brings.skills !== undefined && !areTexts(brings.skills)) return "brings 里的 skills 要是一个个名字";
  const openers = (brings.openers as unknown[] | undefined) ?? [];
  if (!openers.every((o) => isPart(o) && isText(o.name) && isText(o.title) && areTexts(o.extensions))) {
    return "openers 里每一条都要有 name、title 和 extensions";
  }
  return "";
}

/** Reads what stands in the workshop's box: a manifest pages can draw, or what is wrong with it. */
export function readManifest(text: string): { manifest: Manifest } | { problem: string } {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return { problem: "格式不对，检查逗号、引号和括号" };
  }
  if (!isPart(raw)) return { problem: "最外面要是一对大括号" };
  const problem = problemOf(raw);
  return problem ? { problem } : { manifest: raw as unknown as Manifest };
}
