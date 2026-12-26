// The shell's domain vocabulary: aliases over the types generated from
// schemas/api.yaml. Components and views import from here, never re-declare.
import type { components } from "./schema.gen";

type S = components["schemas"];

export type ActorRef = S["ActorRef"];
export type Session = S["Session"];
export type SessionEntry = S["SessionEntry"];
export type ToolCall = S["ToolCall"];
export type Setup = S["Setup"];
export type SetupKind = S["SetupKind"];
export type SetupChange = S["SetupChange"];
export type SetupChangeField = S["SetupChangeField"];
export type Task = S["Task"];
export type TaskCreate = S["TaskCreate"];
export type TaskStopped = S["TaskStopped"];
export type TaskUpdate = S["TaskUpdate"];
export type TaskState = S["TaskState"];
export type TaskWorker = S["TaskWorker"];
export type Output = S["Output"];
export type OutputBrief = S["OutputBrief"];
export type OutputDetail = S["OutputDetail"];
export type OutputVersion = S["OutputVersion"];
export type OutputComment = S["OutputComment"];
export type OutputKind = S["OutputKind"];
export type MemoryList = S["MemoryList"];
export type ChatsOverview = S["ChatsOverview"];
export type ChatPerson = S["ChatPerson"];
export type AgentPlugin = S["AgentPlugin"];
export type ActionMode = S["ActionMode"];
export type ActionRun = S["ActionRun"];
export type ViewDescriptor = S["ViewDescriptor"];
export type ViewData = Omit<S["ViewData"], "data"> & { data: Shape };
export type ModelChoice = S["ModelChoice"];
export type ModelSourceState = S["ModelSourceState"];
export type WakeMode = S["WakeMode"];
export type Ask = S["Ask"];
export type AskAnswer = S["AskAnswer"];
export type TraceStep = S["TraceStep"];
export type SessionTrace = S["SessionTrace"];
export type CallContext = S["CallContext"];
export type Tree = S["Tree"];
export type Project = S["Project"];
export type ProjectCreate = S["ProjectCreate"];
export type Branch = S["Branch"];
export type MergeResult = S["MergeResult"];
export type Agent = S["Agent"];
export type AgentDetail = S["AgentDetail"];
export type AgentCreate = S["AgentCreate"];
export type AgentUpdate = S["AgentUpdate"];
export type Worker = S["Worker"];
export type WorkerUpdate = S["WorkerUpdate"];
export type Effort = S["Effort"];
export type ModelsConfig = S["ModelsConfig"];
export type Machine = S["Machine"];
export type Overview = S["Overview"];
export type DiffFile = S["DiffFile"];
export type FileTreeResponse = S["FileTreeResponse"];
export type FileContent = S["FileContent"];
export type AppearanceUpdate = S["AppearanceUpdate"];
export type Usage = S["Usage"];
export type Plugin = S["Plugin"];
export type PluginDetail = S["PluginDetail"];
export type PluginSettings = S["PluginSettings"];
export type MarketEntry = S["MarketEntry"];
export type PluginAccount = S["PluginAccount"];
export type PluginCheck = S["PluginCheck"];
export type AskFields = S["AskFields"];
export type Skill = S["Skill"];
export type Binding = S["Binding"];
export type BindingCreate = S["BindingCreate"];
export type Schedule = S["Schedule"];
export type ScheduleCreate = S["ScheduleCreate"];
export type ScheduleUpdate = S["ScheduleUpdate"];
export type WorkerInstall = S["WorkerInstall"];
export type LiveClientMessage = S["LiveClientMessage"];
export type LiveServerMessage = S["LiveServerMessage"];
export type LiveDataFrame = S["LiveDataFrame"];

/** Plugin data shapes (events.schema.json `Shape`) keyed by their real
 *  `type`: the generated union names its discriminators after the schemas. */
type Typed<T, K extends string> = Omit<T, "type"> & { type: K };
type ShapeRows = Typed<S["Rows"], "rows">;
export type ShapeRow = S["Row"];
type ShapeNumber = Typed<S["Number"], "number">;
type ShapeMarkdown = Typed<S["Markdown"], "markdown">;
type ShapeDiff = Typed<S["$defs-Diff"], "diff">;
export type ShapeDiffFile = S["$defs-DiffFile"];
type ShapeFileTree = Typed<S["FileTree"], "file_tree">;
export type ShapeFileNode = S["FileNode"];
type ShapeUrl = Typed<S["Url"], "url">;
export type ShapeButton = S["Button"];
export type ShapeTone = S["Tone"];
type ShapeFacts = Typed<S["Facts"], "facts">;
type ShapeMetrics = Typed<S["Metrics"], "metrics">;
export type ShapeAgenda = Typed<S["Agenda"], "agenda">;
export type ShapeForm = Typed<S["Form"], "form">;
export type ShapePages = Typed<S["Pages"], "pages">;
export type ShapeSpot = S["Spot"];
export type Shape =
  | ShapeRows
  | ShapeNumber
  | ShapeMarkdown
  | ShapeDiff
  | ShapeFileTree
  | ShapeUrl
  | ShapeFacts
  | ShapeMetrics
  | ShapeAgenda
  | ShapeForm
  | ShapePages;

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

/** One-line plain text from Markdown for places that cannot render it (a
 * done row's summary): marks dropped, first non-empty line, cut short. */
export function plainSummary(text: string | null | undefined, limit = 80): string {
  if (!text) return "";
  for (const raw of text.split("\n")) {
    const line = raw
      .replace(/^\s*(#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)/, "")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/(\*\*|`|\*)(.+?)\1/g, "$2")
      .replace(/(?<!\w)(__|_)(.+?)\1(?!\w)/g, "$2")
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
