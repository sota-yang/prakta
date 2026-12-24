import type { SessionEntry, ToolCall } from "../api/types";

/** Entries with the same key in a row are one speaker going on. */
export function speakerKey(e: SessionEntry): string {
  if (e.kind === "divider") return `day:${e.id}`;
  if (e.kind === "handoff") return "a2a";
  if (e.kind === "note") return `note:${e.id}`;
  if (e.speaker.kind === "owner") return "me";
  if (e.speaker.kind === "person") return `in:${e.speaker.name}`;
  return `ag:${e.speaker.id}`;
}

/** What the people of a chat cannot see. An ask stands outside of it. */
function isPrivate(e: SessionEntry): boolean {
  if (e.kind === "ask") return false;
  return e.kind === "handoff" || e.side_talk === true;
}

/** Entries that may stand among those without ending them. */
function keepsBand(e: SessionEntry): boolean {
  return (e.kind === "tool" || e.kind === "note") && e.side_talk !== false;
}

export interface TimelineGroup {
  /** Index in the entries array. */
  index: number;
  entry: SessionEntry;
  /** True when the previous rendered entry had the same speaker run. */
  sameSpeaker: boolean;
  /** The first of what the chat does not see. */
  bandStart: boolean;
  inBand: boolean;
}

/** Where speakers change and where a chat's unseen parts begin and end; only a chat has those. */
export function planTimeline(entries: SessionEntry[], chat = false): TimelineGroup[] {
  let prev = "";
  let band = false;
  const out: TimelineGroup[] = [];
  entries.forEach((entry, index) => {
    const priv = chat && isPrivate(entry);
    let bandStart = false;
    if (priv && !band) {
      band = true;
      prev = "";
      bandStart = true;
    } else if (band && !priv && !keepsBand(entry)) {
      band = false;
      prev = "";
    }
    const key = speakerKey(entry);
    const sameSpeaker = prev === key && key !== "a2a";
    prev = key;
    out.push({ index, entry, sameSpeaker, bandStart, inBand: band });
  });
  return out;
}

/** A tool entry's steps; a single-step card may carry only `tool`. */
export function stepsOf(e: SessionEntry): ToolCall[] {
  return e.tools?.length ? e.tools : e.tool ? [e.tool] : [];
}

/** The work on the way to an answer, told in one line. */
export interface Stretch {
  /** Index of its first entry. */
  start: number;
  /** Index after its last entry; the answer it led to, if any, sits here. */
  end: number;
  /** Seconds from its first entry to that answer, else to its last entry. */
  seconds: number;
  /** An entry of it is live, or the session runs and it ends the timeline. */
  live: boolean;
}

/** What only leads to an answer. A chat's people saw every message, so none of those is hidden. */
function onTheWay({ entry: e, inBand }: TimelineGroup): boolean {
  if (inBand) return false;
  if (e.kind === "message") return e.answer === false;
  if (e.kind === "handoff") return e.handoff?.direction !== "inbox";
  if (e.kind === "note") return e.side_talk === true;
  return e.kind === "tool" || e.kind === "thought";
}

/** Everything between two things that are to be read is one stretch of work. */
export function stretches(
  entries: SessionEntry[],
  {
    running = false,
    chat = false,
    plan = planTimeline(entries, chat),
  }: { running?: boolean; chat?: boolean; plan?: TimelineGroup[] } = {},
): Stretch[] {
  const out: Stretch[] = [];
  let start = 0;
  while (start < plan.length) {
    let end = start;
    while (end < plan.length && onTheWay(plan[end]!)) end += 1;
    if (end > start) {
      const answer = entries[end]?.answer ? entries[end] : undefined;
      const seconds = (Date.parse((answer ?? entries[end - 1]!).at) - Date.parse(entries[start]!.at)) / 1000;
      out.push({
        start,
        end,
        seconds: Number.isFinite(seconds) ? Math.max(0, seconds) : 0,
        live: entries.slice(start, end).some((e) => e.live) || (running && end === plan.length),
      });
    }
    start = Math.max(end, start + 1);
  }
  return out;
}

/** The server's tool-card duration wording, plus hours for long runs; nothing to say under a second. */
export function spanLabel(seconds: number): string {
  if (seconds < 1) return "";
  const s = Math.round(seconds);
  if (s < 60) return `${s} 秒`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} 分钟`;
  return m % 60 ? `${Math.floor(m / 60)} 小时 ${m % 60} 分钟` : `${m / 60} 小时`;
}
