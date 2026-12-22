import type { SessionEntry, ToolCall } from "../api/types";

/** Speaker-run key matching the prototype's `prev` bookkeeping. */
export function speakerKey(e: SessionEntry): string {
  if (e.kind === "divider") return `day:${e.id}`;
  if (e.kind === "handoff") return "a2a";
  if (e.kind === "note") return `note:${e.id}`;
  if (e.speaker.kind === "owner") return "me";
  if (e.speaker.kind === "person") return `in:${e.speaker.name}`;
  return `ag:${e.speaker.id}`;
}

/**
 * Entries the chat cannot see go into the side-talk band. The server marks
 * them with `side_talk`; agent-to-agent rows are always side talk, and an
 * ask always stands outside the band (prototype `priv`).
 */
export function isPrivate(e: SessionEntry): boolean {
  if (e.kind === "ask") return false;
  return e.kind === "handoff" || e.side_talk === true;
}

/** Entries that may sit inside an open band without closing it. */
export function keepsBand(e: SessionEntry): boolean {
  return (e.kind === "tool" || e.kind === "note") && e.side_talk !== false;
}

export interface TimelineGroup {
  /** Index in the entries array. */
  index: number;
  entry: SessionEntry;
  /** True when the previous rendered entry had the same speaker run. */
  sameSpeaker: boolean;
  /** True when this entry opens a side-talk band. */
  bandStart: boolean;
  /** True when the band closes before this entry (render closing tag). */
  bandEnd: boolean;
  inBand: boolean;
}

/**
 * Pure reduction mirroring `sessionView`'s band/prev state machine, exposed
 * for tests and for the component.
 */
export function planTimeline(entries: SessionEntry[]): TimelineGroup[] {
  let prev = "";
  let band = false;
  const out: TimelineGroup[] = [];
  entries.forEach((entry, index) => {
    const priv = isPrivate(entry);
    let bandStart = false;
    let bandEnd = false;
    if (priv && !band) {
      band = true;
      prev = "";
      bandStart = true;
    } else if (band && !priv && !keepsBand(entry)) {
      band = false;
      prev = "";
      bandEnd = true;
    }
    const key = speakerKey(entry);
    const sameSpeaker = prev === key && key !== "a2a";
    prev = key;
    out.push({ index, entry, sameSpeaker, bandStart, bandEnd, inBand: band });
  });
  return out;
}

/** A tool entry's steps; a single-step card may carry only `tool`. */
export function stepsOf(e: SessionEntry): ToolCall[] {
  return e.tools?.length ? e.tools : e.tool ? [e.tool] : [];
}

/** A step as one status line: Bash shows only its command, and a trailing
 * `+12 −3` change count is dropped. */
export function stepLabel(step: ToolCall | undefined): string {
  if (!step) return "";
  const text = [step.name === "Bash" ? "" : step.name, step.arg].filter(Boolean).join(" ");
  return text.replace(/ [+][\d,]+( [−-][\d,]+)?$/, "");
}

/**
 * A reply's process under one row: a maximal run of one agent's or
 * worker's message/tool/thought entries outside a band, minus the run's
 * final message (its last entry, when that is a message).
 */
export interface TurnFold {
  /** Index of the run's first entry. */
  start: number;
  /** Index after the last folded entry; the final message, if any, sits here. */
  end: number;
  /** Index after the run's last entry. */
  runEnd: number;
  /** Tool steps among the folded entries. */
  steps: number;
  /** Seconds from the run's first entry to its last. */
  seconds: number;
  /** An entry of the run is live, or the session runs and the run ends the timeline. */
  live: boolean;
  /** Label of the latest folded tool step. */
  now: string;
}

function runKey(g: TimelineGroup, chat: boolean): string | null {
  const e = g.entry;
  if (g.inBand || (e.kind !== "message" && e.kind !== "tool" && e.kind !== "thought")) return null;
  // In a chat place every message was posted to the chat; hiding one would
  // misrepresent what the other people saw.
  if (chat && e.kind === "message") return null;
  if (e.speaker.kind !== "agent" && e.speaker.kind !== "worker") return null;
  return speakerKey(e);
}

export function turnFolds(
  entries: SessionEntry[],
  {
    running = false,
    chat = false,
    plan = planTimeline(entries),
  }: { running?: boolean; chat?: boolean; plan?: TimelineGroup[] } = {},
): TurnFold[] {
  const out: TurnFold[] = [];
  let i = 0;
  while (i < plan.length) {
    const key = runKey(plan[i]!, chat);
    if (!key) {
      i += 1;
      continue;
    }
    let j = i + 1;
    while (j < plan.length && runKey(plan[j]!, chat) === key) j += 1;
    const run = plan.slice(i, j).map((g) => g.entry);
    const end = run[run.length - 1]!.kind === "message" ? j - 1 : j;
    // Consecutive messages with no work between them stay as they are.
    const work = run.slice(0, end - i).some((e) => e.kind === "tool" || e.kind === "thought");
    if (end > i && work) {
      const tools = run.slice(0, end - i).filter((e) => e.kind === "tool").map(stepsOf);
      const seconds = (Date.parse(run[run.length - 1]!.at) - Date.parse(run[0]!.at)) / 1000;
      out.push({
        start: i,
        end,
        runEnd: j,
        steps: tools.reduce((n, s) => n + s.length, 0),
        seconds: Number.isFinite(seconds) ? Math.max(0, seconds) : 0,
        live: run.some((e) => e.live) || (running && j === plan.length),
        now: stepLabel(tools.filter((s) => s.length).at(-1)?.at(-1)),
      });
    }
    i = j;
  }
  return out;
}

/** The server's tool-card duration wording, plus hours for long runs. */
function spanLabel(seconds: number): string {
  if (seconds < 1) return "不到 1 秒";
  const s = Math.round(seconds);
  if (s < 60) return `${s} 秒`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} 分钟`;
  return m % 60 ? `${Math.floor(m / 60)} 小时 ${m % 60} 分钟` : `${m / 60} 小时`;
}

/** A finished fold's row, e.g. `工作了 39 秒 · 6 步`. */
export function workedFor(fold: Pick<TurnFold, "seconds" | "steps">): string {
  const span = `用时 ${spanLabel(fold.seconds)}`;
  return fold.steps ? `${span} · ${fold.steps} 步` : span;
}
