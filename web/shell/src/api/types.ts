// The shell's domain vocabulary: aliases over the types generated from
// schemas/api.yaml. Components and views import from here, never re-declare.
import type { components } from "./schema.gen";

type S = components["schemas"];

export type ActorRef = S["ActorRef"];
export type Place = S["Place"];
export type Session = S["Session"];
export type SessionStatus = S["SessionStatus"];
export type SessionEntry = S["SessionEntry"];
export type SessionEntryPage = S["SessionEntryPage"];
export type ToolCall = S["ToolCall"];
export type ReportLine = S["ReportLine"];
export type ChangeStat = S["ChangeStat"];
export type SessionCreate = S["SessionCreate"];
export type Task = S["Task"];
export type TaskCreate = S["TaskCreate"];
export type Ask = S["Ask"];
export type AskAnswer = S["AskAnswer"];
export type AskAnswerResult = S["AskAnswerResult"];
export type AskExtraAction = S["AskExtraAction"];
export type Thing = S["Thing"];
export type ThingTrace = S["ThingTrace"];
export type TraceLane = S["TraceLane"];
export type TraceStep = S["TraceStep"];
export type SessionTrace = S["SessionTrace"];
export type Tree = S["Tree"];
export type TreeAgent = S["TreeAgent"];
export type TreeAgentSession = S["TreeAgentSession"];
export type TreeProject = S["TreeProject"];
export type TreeProjectBranch = S["TreeProjectBranch"];
export type Project = S["Project"];
export type ProjectCreate = S["ProjectCreate"];
export type Branch = S["Branch"];
export type WorkspaceStatus = S["WorkspaceStatus"];
export type PullRequest = S["PullRequest"];
export type RepoCandidate = S["RepoCandidate"];
export type Agent = S["Agent"];
export type AgentDetail = S["AgentDetail"];
export type AgentCreate = S["AgentCreate"];
export type AgentUpdate = S["AgentUpdate"];
export type SessionContext = S["SessionContext"];
export type AgentThings = S["AgentThings"];
export type DoneEntry = S["DoneEntry"];
export type Worker = S["Worker"];
export type WorkerModel = S["WorkerModel"];
export type WorkerUpdate = S["WorkerUpdate"];
export type Effort = S["Effort"];
export type Tier = S["Tier"];
export type QuickTier = S["QuickTier"];
export type SessionTarget = S["SessionTarget"];
export type SessionUpdate = S["SessionUpdate"];
export type ModelsConfig = S["ModelsConfig"];
export type Machine = S["Machine"];
export type Overview = S["Overview"];
export type OverviewRunningRow = S["OverviewRunningRow"];
export type Card = S["Card"];
export type Diff = S["Diff"];
export type DiffFile = S["DiffFile"];
export type FileTreeResponse = S["FileTreeResponse"];
export type FileContent = S["FileContent"];
export type Preview = S["Preview"];
export type AgentFile = S["AgentFile"];
export type FileCommit = S["FileCommit"];
export type FileChange = S["FileChange"];
export type GeneralSettings = S["GeneralSettings"];
export type AppearanceSettings = S["AppearanceSettings"];
export type AppearanceUpdate = S["AppearanceUpdate"];
export type AboutInfo = S["AboutInfo"];
export type Usage = S["Usage"];
export type Plugin = S["Plugin"];
export type PluginDetail = S["PluginDetail"];
export type PluginSettings = S["PluginSettings"];
export type MarketEntry = S["MarketEntry"];
export type MarketSource = S["MarketSource"];
export type Skill = S["Skill"];
export type SkillFile = S["SkillFile"];
export type Binding = S["Binding"];
export type BindingCreate = S["BindingCreate"];
export type UnboundChat = S["UnboundChat"];
export type Schedule = S["Schedule"];
export type ScheduleCreate = S["ScheduleCreate"];
export type ScheduleUpdate = S["ScheduleUpdate"];
export type MachineJoin = S["MachineJoin"];
export type WorkerInstall = S["WorkerInstall"];
export type AuthSession = S["AuthSession"];
export type LiveClientMessage = S["LiveClientMessage"];
export type LiveServerMessage = S["LiveServerMessage"];
export type LiveDataFrame = S["LiveDataFrame"];
export type PanelDescriptor = S["PanelDescriptor"];

/** Plugin data shapes (events.schema.json `Shape`) keyed by their real
 *  `type`: the generated union names its discriminators after the schemas. */
type Typed<T, K extends string> = Omit<T, "type"> & { type: K };
export type ShapeRows = Typed<S["Rows"], "rows">;
export type ShapeRow = S["Row"];
export type ShapeNumber = Typed<S["Number"], "number">;
export type ShapeMarkdown = Typed<S["Markdown"], "markdown">;
export type ShapeDiff = Typed<S["$defs-Diff"], "diff">;
export type ShapeDiffFile = S["$defs-DiffFile"];
export type ShapeFileTree = Typed<S["FileTree"], "file_tree">;
export type ShapeFileNode = S["FileNode"];
export type ShapeUrl = Typed<S["Url"], "url">;
export type Shape = ShapeRows | ShapeNumber | ShapeMarkdown | ShapeDiff | ShapeFileTree | ShapeUrl;
export type PanelData = Omit<S["PanelData"], "data"> & { data: Shape };

/** Glyph classes of `.st` (prototype `st()`); API statuses map onto them. */
export type Glyph = "idle" | "run" | "wait" | "done" | "err" | "upd";

export function glyphOf(status: SessionStatus | Glyph | null | undefined): Glyph {
  switch (status) {
    case "running":
    case "run":
      return "run";
    case "waiting":
    case "wait":
      return "wait";
    case "done":
      return "done";
    case "failed":
    case "err":
      return "err";
    case "upd":
      return "upd";
    default:
      return "idle";
  }
}

/** Named agent colours (SOUL.md `color:`) and their hue, as in the prototype. */
export const AGENT_COLORS: ReadonlyArray<readonly [string, string, number]> = [
  ["olive", "橄榄", 115],
  ["teal", "青", 190],
  ["cyan", "湖蓝", 215],
  ["blue", "蓝", 245],
  ["indigo", "靛", 268],
  ["violet", "紫", 290],
  ["magenta", "品红", 325],
  ["pink", "粉", 350],
];

export function hueOf(color: string | null | undefined): number | undefined {
  if (color == null || color === "") return undefined;
  const named = AGENT_COLORS.find(([k]) => k === color);
  if (named) return named[2];
  const n = Number(color);
  return Number.isFinite(n) ? n : undefined;
}

/** Display text of an ask's answer record. */
export function answerText(ask: Ask): string {
  const a = ask.answer;
  if (!a) return "";
  if (a.kind === "option" && a.option_index != null) {
    return ask.options[a.option_index]?.label ?? a.text ?? "";
  }
  return a.text ?? "";
}

/** `HH:MM` in the viewer's local zone; the API sends instants as UTC. */
export function clock(at: string | null | undefined): string {
  if (!at) return "";
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) {
    const m = /T(\d{2}:\d{2})/.exec(at);
    return m ? m[1]! : "";
  }
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

/** Prototype duration wording: `25 分`, `1 小时 2 分`. */
export function minutesLabel(n: number | null | undefined): string {
  if (n == null) return "";
  if (n < 60) return `${n} 分`;
  const h = Math.floor(n / 60);
  const m = n % 60;
  return m ? `${h} 小时 ${m} 分` : `${h} 小时`;
}

/** One-line plain text from Markdown for places that cannot render it (a
 * done row's summary): marks dropped, first non-empty line, cut short. */
export function plainSummary(text: string | null | undefined, limit = 80): string {
  if (!text) return "";
  for (const raw of text.split("\n")) {
    const line = raw
      .replace(/^\s*(#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)/, "")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/(\*\*|__|`|\*|_)(.+?)\1/g, "$2")
      .trim();
    if (!line) continue;
    return line.length > limit ? `${line.slice(0, limit - 1)}…` : line;
  }
  return "";
}

/** Puts a space where CJK text meets Latin letters or digits, as the prototype's copy does. */
export function cjkSpace(text: string): string {
  return text
    .replace(/([㐀-鿿])([A-Za-z0-9@])/g, "$1 $2")
    .replace(/([A-Za-z0-9])([㐀-鿿])/g, "$1 $2");
}

export function isWorkerSession(s: Pick<Session, "kind" | "actor">): boolean {
  return s.kind === "worker" || s.actor.kind === "worker";
}

const CHANNEL_NAMES: Record<string, string> = { telegram: "Telegram", tg: "Telegram", feishu: "飞书", fs: "飞书", web: "网页" };

/** The service a chat runs on, as people call it; the bot and the owner's own account are the same service. */
export function channelName(id: string | null | undefined): string | undefined {
  return id ? (CHANNEL_NAMES[id.replace(/[-_]own$/, "")] ?? id) : undefined;
}
