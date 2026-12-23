import { plainSummary, type SessionEntry, type ToolCall } from "../api/types";
import { stepsOf } from "./timelineModel";

// Tool calls in words, for someone who does not read commands. Engines name
// their tools differently, so a kind is matched on the lower-cased name.
type WorkKind = "read" | "search" | "edit" | "run" | "web" | "delegate" | "plan" | "other";

const KINDS: ReadonlyArray<readonly [WorkKind, RegExp]> = [
  ["web", /web|fetch|browser|^http/],
  ["plan", /todo|plan/],
  ["delegate", /^(task|agent|spawn)/],
  ["edit", /edit|write|patch|notebook/],
  ["search", /grep|glob|search|find|^ls$|list/],
  ["read", /read|view|open|cat/],
  ["run", /bash|shell|exec|command|run|terminal/],
];

const WORDS: Record<WorkKind, { now: string; done: string; count: (n: number) => string }> = {
  read: { now: "正在看", done: "看了", count: (n) => `看了 ${n} 个文件` },
  search: { now: "正在查找", done: "查找", count: (n) => `查找 ${n} 次` },
  edit: { now: "正在改", done: "改了", count: (n) => `改了 ${n} 个文件` },
  run: { now: "正在运行命令", done: "运行命令", count: (n) => `运行 ${n} 条命令` },
  web: { now: "正在查网页", done: "查网页", count: (n) => `查了 ${n} 个网页` },
  delegate: { now: "正在分头处理", done: "分头处理", count: (n) => `分出 ${n} 件事` },
  plan: { now: "正在理清步骤", done: "理清步骤", count: () => "理清步骤" },
  other: { now: "正在使用工具", done: "使用工具", count: (n) => `用了 ${n} 次工具` },
};

/** The order things are named in a summary: what changed first. */
const ORDER: readonly WorkKind[] = ["edit", "run", "read", "search", "web", "delegate", "plan", "other"];

export function workKind(name: string): WorkKind {
  const n = name.toLowerCase();
  return KINDS.find(([, re]) => re.test(n))?.[0] ?? "other";
}

/** The file a call names, without its directory and a trailing `+12 −3`. */
function fileOf(step: ToolCall): string {
  const path = (step.arg ?? "").replace(/ [+][\d,]+( [−-][\d,]+)?$/, "").trim();
  return path.split("/").pop() ?? "";
}

/** One call: `正在改 forward.py`, `运行命令`. */
export function stepText(step: ToolCall, live = false): string {
  const kind = workKind(step.name);
  const words = WORDS[kind];
  const file = kind === "read" || kind === "edit" ? fileOf(step) : "";
  const text = live ? words.now : words.done;
  return file ? `${text} ${file}` : text;
}

/** What the server says a run is doing (`Edit relay/forward.py`), in words. */
export function nowText(now: string | null | undefined): string {
  const text = (now ?? "").trim();
  if (!text) return "";
  const space = text.indexOf(" ");
  const name = space < 0 ? text : text.slice(0, space);
  // Only a tool name starts with a capital and no other mark; a bare command is a command.
  if (/^[A-Z][A-Za-z]+$/.test(name)) return stepText({ name, arg: space < 0 ? "" : text.slice(space + 1) }, true);
  return /[㐀-鿿]/.test(text) ? text : WORDS.run.now;
}

/** `改了 2 个文件、运行 3 条命令`; at most three kinds. */
export function workSummary(steps: readonly ToolCall[]): string {
  const byKind = new Map<WorkKind, Set<string>>();
  steps.forEach((s, i) => {
    const kind = workKind(s.name);
    // The same file read twice is one file; anything else counts each time.
    const what = kind === "read" || kind === "edit" ? (s.arg ?? "").split(" ")[0] || `#${i}` : `#${i}`;
    byKind.set(kind, (byKind.get(kind) ?? new Set()).add(what));
  });
  return ORDER.filter((k) => byKind.has(k))
    .slice(0, 3)
    .map((k) => WORDS[k].count(byKind.get(k)!.size))
    .join("、");
}

export interface WorkStep {
  id: string;
  /** What the agent said it was about to do, else the calls in words. */
  text: string;
  said: boolean;
  tools: ToolCall[];
}

/** A stretch of work as steps: each remark of the agent starts one, the calls after it belong to it. */
export function workSteps(entries: readonly SessionEntry[]): WorkStep[] {
  const steps: WorkStep[] = [];
  for (const e of entries) {
    if (e.kind === "message") {
      const text = plainSummary(e.text, 160);
      if (text) steps.push({ id: e.id, text, said: true, tools: [] });
    } else if (e.kind === "tool") {
      const last = steps[steps.length - 1];
      if (last) last.tools.push(...stepsOf(e));
      else steps.push({ id: e.id, text: "", said: false, tools: [...stepsOf(e)] });
    }
  }
  return steps.map((s) => (s.said ? s : { ...s, text: workSummary(s.tools) }));
}

/** Whether any of the calls changed a file. */
export function editedFiles(entries: readonly SessionEntry[]): boolean {
  return entries.some((e) => e.kind === "tool" && stepsOf(e).some((s) => workKind(s.name) === "edit" && s.status !== "error"));
}
