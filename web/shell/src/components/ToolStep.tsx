import { proposedDiff, toolError } from "@initxy/noeta-ui";
import { useState } from "react";
import { useToolCall } from "../api/queries";
import type { DiffFile, ToolCall } from "../api/types";
import { DiffView } from "./panes";

/** Lines of a result shown before "显示全部 N 行". */
const FOLD_LINES = 12;

const str = (v: unknown): string => (typeof v === "string" ? v : v == null ? "" : JSON.stringify(v, null, 2));

/** What an edit tool's input changes, as a diff of the old text replaced by
 * the new (Claude Code's Edit/Write/MultiEdit/NotebookEdit; Codex's Edit
 * carries unified diffs per file). */
export function editDiff(name: string, input: Record<string, unknown>): DiffFile | null {
  const path = str(input.file_path ?? input.notebook_path ?? input.path);
  let diff: string | null = null;
  if (name === "Write") diff = proposedDiff("", str(input.content));
  else if (name === "Edit" && ("old_string" in input || "new_string" in input))
    diff = proposedDiff(str(input.old_string), str(input.new_string));
  else if (name === "NotebookEdit") diff = proposedDiff("", str(input.new_source));
  else if (name === "MultiEdit" && Array.isArray(input.edits))
    diff = (input.edits as Array<Record<string, unknown>>)
      .map((e) => proposedDiff(str(e.old_string), str(e.new_string)))
      .join("\n");
  else if (name === "Edit" && Array.isArray(input.changes))
    diff = (input.changes as Array<Record<string, unknown>>).map((c) => str(c.diff)).join("\n");
  if (diff === null) return null;
  const lines = diff.split("\n").filter((l) => l !== "" && !l.startsWith("+++") && !l.startsWith("---"));
  const hunks = lines.map((text) => ({
    type: text.startsWith("@@") ? ("hunk" as const) : text.startsWith("+") ? ("add" as const) : text.startsWith("-") ? ("remove" as const) : ("context" as const),
    text,
  }));
  return {
    path: path || name,
    added: hunks.filter((h) => h.type === "add").length,
    removed: hunks.filter((h) => h.type === "remove").length,
    hunks,
  };
}

/** A tool's result: long ones folded to their first lines until asked. */
export function ToolResult({ text: given, lines, error }: { text: string; lines?: number; error?: boolean }) {
  const text = error ? toolError(given) : given;
  const all = text.split("\n");
  const total = Math.max(lines ?? 0, all.length);
  const long = total > FOLD_LINES + 3;
  const [open, setOpen] = useState(false);
  return (
    <div className={`tres${error ? " err" : ""}`}>
      <pre>{long && !open ? all.slice(0, FOLD_LINES).join("\n") : text}</pre>
      {long ? (
        <button type="button" className="tfold" onClick={() => setOpen(!open)}>
          {open ? "收起" : `显示全部 ${total} 行`}
        </button>
      ) : null}
    </div>
  );
}

/** The input a call got, shown under its line: a diff for an edit, the
 * command for a shell, the rest as key: value lines. */
function ToolInput({ call }: { call: ToolCall }) {
  const input = (call.input ?? {}) as Record<string, unknown>;
  const diff = editDiff(call.name, input);
  if (diff) return <DiffView files={[diff]} />;
  const entries = Object.entries(input).filter(([, v]) => v !== null && v !== undefined && v !== "");
  if (!entries.length) return null;
  if (call.name === "Bash" && typeof input.command === "string") {
    return <pre className="tin">{input.command}</pre>;
  }
  return (
    <pre className="tin">
      {entries.map(([k, v]) => {
        const text = str(v);
        return (
          <span key={k}>
            <b>{k}</b>
            {text.includes("\n") ? `:\n${text}` : `: ${text}`}
            {"\n"}
          </span>
        );
      })}
    </pre>
  );
}

/** A call's input and result under its line. */
function StepDetail({ call, failed }: { call: ToolCall; failed: boolean }) {
  return (
    <div className="stpd">
      <ToolInput call={call} />
      {call.result ? <ToolResult text={call.result} lines={call.result_lines} error={failed} /> : null}
    </div>
  );
}

/** The detail of a step the entry carries cut, fetched whole. */
function WholeStep({ step, source, failed }: { step: ToolCall; source: StepSource; failed: boolean }) {
  const whole = useToolCall(source.sessionId, source.seq, source.index);
  return (
    <>
      <StepDetail call={whole.data ?? step} failed={failed} />
      {whole.isError ? <div className="tres err">无法加载完整内容</div> : null}
    </>
  );
}

export interface StepSource {
  sessionId: string;
  seq: number;
  index: number;
}

/** A tool's result first line as a step shows it: Read prefixes every line
 * with its number and a tab, which is noise on the one-line summary. */
export function summaryLine(step: ToolCall): string {
  const text = step.status === "error" ? toolError(step.result ?? "") : (step.result ?? "");
  const first = text.split("\n")[0] ?? "";
  return step.name === "Read" ? first.replace(/^\s*\d+\t/, "") : first;
}

/** One `cmd — output` step with the verb bolded; a click opens its whole
 * input and result (fetched when the entry carries them cut). */
export function StepLine({ step, source }: { step: ToolCall; source?: StepSource }) {
  const [open, setOpen] = useState(false);
  const cmd = [step.name, step.arg].filter(Boolean).join(" ");
  const i = cmd.indexOf(" ");
  const verb = i < 0 ? cmd : cmd.slice(0, i);
  const rest = i < 0 ? "" : cmd.slice(i);
  const failed = step.status === "error";
  const firstLine = summaryLine(step);
  const detail = step.input !== undefined || !!step.result;
  const cls = `stp${failed ? " err" : ""}${step.status === "running" ? " run" : ""}${open ? " open" : ""}`;
  const line = (
    <>
      {failed ? (
        <span className="x" aria-label="失败">
          ✕
        </span>
      ) : null}
      <b>{verb}</b>
      {rest}
      {firstLine ? <> <span className="o">{firstLine}</span></> : null}
    </>
  );
  if (!detail) return <div className={cls}>{line}</div>;
  return (
    <div className={cls}>
      <button type="button" className="stph" aria-expanded={open} onClick={() => setOpen(!open)}>
        {line}
      </button>
      {open && step.cut && source && step.status !== "running" ? (
        <WholeStep step={step} source={source} failed={failed} />
      ) : open ? (
        <StepDetail call={step} failed={failed} />
      ) : null}
    </div>
  );
}
