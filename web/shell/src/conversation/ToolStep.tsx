import { proposedDiff, toolError } from "@sota-yang/noeta-ui";
import { useState } from "react";
import { useToolCall } from "../api/queries";
import type { ToolCall } from "../api/types";
import { cx } from "../ui/controls";
import { changesOfPatch, type FileChanges } from "../ui/diff";
import { DiffFiles } from "../ui/DiffFiles";
import { toolTitle } from "./workSteps";

/** Lines of a result shown before the rest is asked for. */
const FOLD_LINES = 12;

const str = (v: unknown): string => (typeof v === "string" ? v : v == null ? "" : JSON.stringify(v, null, 2));

/** What an edit tool's input changes, as the engines name those tools and their inputs. */
export function editDiff(name: string, input: Record<string, unknown>): FileChanges | null {
  const path = str(input.file_path ?? input.notebook_path ?? input.path);
  let patch: string | null = null;
  if (name === "Write") patch = proposedDiff("", str(input.content));
  else if (name === "Edit" && ("old_string" in input || "new_string" in input))
    patch = proposedDiff(str(input.old_string), str(input.new_string));
  else if (name === "NotebookEdit") patch = proposedDiff("", str(input.new_source));
  else if (name === "MultiEdit" && Array.isArray(input.edits))
    patch = (input.edits as Array<Record<string, unknown>>).map((e) => proposedDiff(str(e.old_string), str(e.new_string))).join("\n");
  else if (name === "Edit" && Array.isArray(input.changes))
    patch = (input.changes as Array<Record<string, unknown>>).map((c) => str(c.diff)).join("\n");
  if (patch === null) return null;
  const file = changesOfPatch({ path: path || name, patch });
  return {
    ...file,
    added: file.lines.filter((l) => l.kind === "add").length,
    removed: file.lines.filter((l) => l.kind === "remove").length,
  };
}

function ToolInput({ call }: { call: ToolCall }) {
  const input = (call.input ?? {}) as Record<string, unknown>;
  const diff = editDiff(call.name, input);
  if (diff) return <DiffFiles files={[diff]} />;
  const entries = Object.entries(input).filter(([, v]) => v !== null && v !== undefined && v !== "");
  if (!entries.length) return null;
  if (call.name === "Bash" && typeof input.command === "string") return <pre>{input.command}</pre>;
  return (
    <pre>
      {entries.map(([k, v]) => {
        const text = str(v);
        return `${k}:${text.includes("\n") ? "\n" : " "}${text}`;
      }).join("\n")}
    </pre>
  );
}

function ToolResult({ given, lines, error }: { given: string; lines?: number; error: boolean }) {
  const [open, setOpen] = useState(false);
  const text = error ? toolError(given) : given;
  const all = text.split("\n");
  const total = Math.max(lines ?? 0, all.length);
  const long = total > FOLD_LINES + 3;
  return (
    <>
      <pre className={error ? "err" : undefined}>{long && !open ? all.slice(0, FOLD_LINES).join("\n") : text}</pre>
      {long ? (
        <button type="button" className="tx" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "收起" : `展开全部 ${total} 行`}
        </button>
      ) : null}
    </>
  );
}

/** What went into a call and what came out. */
export function ToolDetails({ call }: { call: ToolCall }) {
  return (
    <div className="stepd">
      <ToolInput call={call} />
      {call.result ? <ToolResult given={call.result} lines={call.result_lines} error={call.status === "error"} /> : null}
    </div>
  );
}

export interface StepSource {
  sessionId: string;
  seq: number;
  index: number;
}

/** The details of a step the entry carries cut, fetched whole. */
function WholeDetails({ call, source }: { call: ToolCall; source: StepSource }) {
  const whole = useToolCall(source.sessionId, source.seq, source.index);
  return (
    <>
      <ToolDetails call={whole.data ?? call} />
      {whole.isError ? <p className="bad">加载失败</p> : null}
    </>
  );
}

/** One call as it was made; a click opens its input and result. */
export function ToolStep({ call, source }: { call: ToolCall; source: StepSource }) {
  const [open, setOpen] = useState(false);
  const failed = call.status === "error";
  return (
    <div className="step">
      <button type="button" className={cx("mono el", failed && "bad")} aria-expanded={open} onClick={() => setOpen(!open)}>
        <b>{toolTitle(call.name)}</b> {call.arg}
        {failed ? <small> 失败</small> : null}
      </button>
      {!open ? null : call.cut && call.status !== "running" ? <WholeDetails call={call} source={source} /> : <ToolDetails call={call} />}
    </div>
  );
}
