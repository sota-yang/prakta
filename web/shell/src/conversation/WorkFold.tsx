import { useState } from "react";
import type { SessionEntry, ToolCall } from "../api/types";
import { Icon } from "../icons";
import { cx } from "../ui/controls";
import { Markdown } from "../ui/Markdown";
import { Handover } from "./Handover";
import { stepsOf } from "./timelineModel";
import { ToolStep, type StepSource } from "./ToolStep";
import { doneIn, stepText, withoutRefused, workSteps, workSummary } from "./workSteps";

interface Work {
  entries: readonly SessionEntry[];
  sessionId: string;
  live: boolean;
  /** How long it took, in words. */
  span?: string;
  /** Opens another conversation it had to do with. */
  onOpen: (sessionId: string) => void;
}

/** What it is at now: its last remark, or the call after it. */
function nowOf(entries: readonly SessionEntry[]): string {
  const last = [...entries].reverse().find((e) => e.kind === "message" || (e.kind === "tool" && stepsOf(e).length));
  if (!last) return "";
  return last.kind === "message" ? (workSteps([last])[0]?.text ?? "") : stepText(stepsOf(last).at(-1)!, true);
}

/**
 * A stretch of work in one line. Opened it is told step by step; a step opens
 * to the calls it was made of, and a call to what went in and came out.
 */
export function WorkFold({ entries, sessionId, live, span, onOpen }: Work) {
  const [open, setOpen] = useState(false);
  const summary = workSummary(doneIn(entries)) || entries.findLast((e) => e.kind === "note")?.text;
  return (
    <div className="fold">
      <button type="button" className={cx("work", live && "live")} aria-expanded={open} onClick={() => setOpen(!open)}>
        {live ? <span className="run" /> : <Icon name="tick" />}
        <span className={cx("el", live && "shim")}>{live ? nowOf(entries) || "思考中" : summary || "已思考"}</span>
        {span && !live ? <span className="mut">{span}</span> : null}
        <Icon name="chev" />
      </button>
      {open ? <Steps entries={entries} sessionId={sessionId} onOpen={onOpen} /> : null}
    </div>
  );
}

interface Told {
  id: string;
  /** What it said it would do, else its calls in words. */
  said?: string;
  thought?: string;
  /** A hand-over, or a note about something in the background. */
  other?: SessionEntry;
  calls: Array<{ call: ToolCall; source: StepSource }>;
}

/** Each remark starts a step; the calls after it belong to it. */
function toldOf(entries: readonly SessionEntry[], sessionId: string): Told[] {
  const out: Told[] = [];
  const last = () => out[out.length - 1];
  for (const e of entries) {
    if (e.kind === "message") out.push({ id: e.id, said: e.text ?? "", calls: [] });
    else if (e.kind === "thought") out.push({ id: e.id, thought: e.text ?? "", calls: [] });
    else if (e.kind === "handoff" || e.kind === "note") out.push({ id: e.id, other: e, calls: [] });
    else if (e.kind === "tool") {
      for (const t of e.thoughts ?? []) out.push({ id: `${e.id}~${t.after}`, thought: t.text, calls: [] });
      const calls = stepsOf(e).map((call, index) => ({ call, source: { sessionId, seq: e.seq, index } }));
      const at = last();
      if (at && at.thought === undefined && !at.other) at.calls.push(...calls);
      else out.push({ id: e.id, calls });
    }
  }
  return out;
}

function Steps({ entries, sessionId, onOpen }: Pick<Work, "entries" | "sessionId" | "onOpen">) {
  const told = toldOf(entries, sessionId);
  // One step without words would only repeat the line above it.
  const bare = told.length === 1 && !!told[0]!.calls.length && !told[0]!.said;
  return (
    <ol className="steps">
      {told.map((s) => (
        <li key={s.id}>
          {s.other ? (
            <Aside entry={s.other} onOpen={onOpen} />
          ) : s.thought !== undefined ? (
            <Thought text={s.thought} />
          ) : bare ? (
            <Calls step={s} />
          ) : (
            <Step step={s} />
          )}
        </li>
      ))}
    </ol>
  );
}

const Aside = ({ entry, onOpen }: { entry: SessionEntry } & Pick<Work, "onOpen">) =>
  entry.kind === "handoff" ? <Handover entry={entry} onOpen={onOpen} /> : <span>{entry.text}</span>;

const Calls = ({ step }: { step: Told }) => step.calls.map((c, i) => <ToolStep key={i} {...c} />);

function Step({ step }: { step: Told }) {
  const [open, setOpen] = useState(false);
  const failed = step.calls.some((c) => c.call.status === "error");
  const calls = step.calls.map((c) => c.call);
  const line = workSummary(withoutRefused(calls)) || workSummary(calls);
  return (
    <>
      {step.said ? <Markdown text={step.said} /> : null}
      {step.calls.length ? (
        <button type="button" className="mut" aria-expanded={open} onClick={() => setOpen(!open)}>
          {line}
          {failed ? "，部分步骤失败" : ""}
          <Icon name="chev" />
        </button>
      ) : null}
      {open ? <Calls step={step} /> : null}
    </>
  );
}

function Thought({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="mut" aria-expanded={open} onClick={() => setOpen(!open)}>
        思考过程
        <Icon name="chev" />
      </button>
      {open ? <p className="thought">{text}</p> : null}
    </>
  );
}
