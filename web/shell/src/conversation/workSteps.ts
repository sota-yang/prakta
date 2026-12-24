import { plainSummary, type SessionEntry, type ToolCall } from "../api/types";
import { stepsOf } from "./timelineModel";

// Tool calls in words, for someone who does not read commands. Engines name
// their tools differently, so a kind is matched on the lower-cased name.
type WorkKind = "read" | "search" | "edit" | "run" | "web" | "delegate" | "plan" | "other" | Own;
/** Prakta's own tools, each a kind of its own, and a Worker's report that came back. */
type Own = "start_task" | "start_worker" | "send_message" | "check_progress" | "stop_work" | "hand_over" | "take_report";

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
  read: { now: "正在读取", done: "读取", count: (n) => `读取 ${n} 个文件` },
  search: { now: "正在搜索", done: "搜索", count: (n) => `搜索 ${n} 次` },
  edit: { now: "正在修改", done: "修改", count: (n) => `修改 ${n} 个文件` },
  run: { now: "正在执行命令", done: "执行命令", count: (n) => `执行 ${n} 条命令` },
  web: { now: "正在访问网页", done: "访问网页", count: (n) => `访问 ${n} 个网页` },
  delegate: { now: "正在委派", done: "委派", count: (n) => `委派 ${n} 个子任务` },
  plan: { now: "正在规划步骤", done: "规划步骤", count: () => "规划步骤" },
  start_task: { now: "正在开任务", done: "开任务", count: (n) => `开 ${n} 个任务` },
  start_worker: { now: "正在派 Worker", done: "派 Worker", count: (n) => `派 ${n} 个 Worker` },
  send_message: { now: "正在发消息", done: "发消息", count: (n) => `发 ${n} 条消息` },
  check_progress: { now: "正在看进展", done: "看进展", count: (n) => `看 ${n} 次进展` },
  stop_work: { now: "正在停止", done: "停止", count: (n) => `停止 ${n} 次` },
  hand_over: { now: "正在交产物", done: "交产物", count: (n) => `交 ${n} 份产物` },
  take_report: { now: "正在看报告", done: "收到报告", count: (n) => `收到 ${n} 份报告` },
  other: { now: "正在调用工具", done: "调用工具", count: (n) => `调用 ${n} 次工具` },
};

/** The order things are named in a summary: what changed first. */
const ORDER: readonly WorkKind[] = [
  ...(["edit", "start_task", "start_worker", "hand_over", "send_message", "stop_work"] as const),
  ...(["run", "read", "search", "web", "delegate", "take_report", "check_progress", "plan", "other"] as const),
];

const isOwn = (name: string): name is Own => name.includes("_") && name in WORDS;

/** What a tool is called where its calls are listed one by one. */
export const toolTitle = (name: string): string => (isOwn(name) ? WORDS[name].done : name);

export function workKind(name: string): WorkKind {
  const n = name.toLowerCase();
  if (isOwn(n)) return n;
  return KINDS.find(([, re]) => re.test(n))?.[0] ?? "other";
}

/** The file a call names, without its directory and a trailing `+12 −3`. */
function fileOf(step: ToolCall): string {
  const path = (step.arg ?? "").replace(/ [+][\d,]+( [−-][\d,]+)?$/, "").trim();
  return path.split("/").pop() ?? "";
}

/** One call: `正在修改 forward.py`, `执行命令`. */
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
  // Only an engine's tool name starts with a capital and no other mark; a bare command is a command.
  if (/^[A-Z][A-Za-z]+$/.test(name) || isOwn(name))
    return stepText({ name, arg: space < 0 ? "" : text.slice(space + 1) }, true);
  return /[㐀-鿿]/.test(text) ? text : WORDS.run.now;
}

/** `修改 2 个文件、执行 3 条命令`; at most three kinds. */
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

const HANDED = { spawn: "start_worker", send: "send_message", child_ended: "take_report", inbox: "" } as const;

/** One of Prakta's own tools that refused did nothing. */
export const withoutRefused = (calls: readonly ToolCall[]) => calls.filter((call) => call.status !== "error" || !isOwn(call.name));

/** What a stretch of work comes to: its calls, and what was handed over and back. */
export function doneIn(entries: readonly SessionEntry[]): ToolCall[] {
  const handedOver = entries.flatMap((e) => (e.kind === "handoff" && HANDED[e.handoff?.direction ?? "inbox"]) || []);
  // The call that made a hand-over stands beside it: one thing, not two.
  const told = [...handedOver];
  const calls = withoutRefused(entries.flatMap(stepsOf)).filter((call) => {
    const at = told.indexOf(call.name as (typeof told)[number]);
    if (at >= 0) told.splice(at, 1);
    return at < 0;
  });
  return [...handedOver.map((name): ToolCall => ({ name })), ...calls];
}

/** `已完成` of `Codex「修额度页」（quota）已完成。`: a Worker's report opens with who it was, and the title may hold brackets too. */
export const endedHow = (line: string): string =>
  line.match(/^[^「（]*(?:「.*」)?（[^（）]*）(.+?)。?$/)?.[1] ?? line.replace(/。$/, "");

interface WorkStep {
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
