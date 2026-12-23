import { describe, expect, test } from "vitest";
import type { SessionEntry, ToolCall } from "../api/types";
import { editedFiles, nowText, stepText, workKind, workSteps, workSummary } from "./workSteps";

const call = (name: string, arg = "", over: Partial<ToolCall> = {}): ToolCall => ({ name, arg, ...over }) as ToolCall;
const tool = (id: string, ...tools: ToolCall[]): SessionEntry => ({ id, kind: "tool", tools }) as unknown as SessionEntry;
const said = (id: string, text: string): SessionEntry => ({ id, kind: "message", text }) as unknown as SessionEntry;

test("each engine's tool names mean the same kind of work", () => {
  expect(["Edit", "MultiEdit", "apply_patch", "write_file"].map(workKind)).toEqual(["edit", "edit", "edit", "edit"]);
  expect(["Bash", "shell", "exec_command"].map(workKind)).toEqual(["run", "run", "run"]);
  expect(["Read", "Grep", "WebFetch", "TodoWrite", "Task"].map(workKind)).toEqual(["read", "search", "web", "plan", "delegate"]);
  expect(workKind("mystery")).toBe("other");
});

describe("in words", () => {
  test("a file is named without its folder or change count", () => {
    expect(stepText(call("Edit", "relay/forward.py +12 −3"))).toBe("改了 forward.py");
    expect(stepText(call("Edit", "relay/forward.py"), true)).toBe("正在改 forward.py");
    expect(stepText(call("Bash", "uv run pytest"), true)).toBe("正在运行命令");
  });
  test("what the server says a run is doing: a tool, a command, or a sentence", () => {
    expect(nowText("Edit relay/forward.py")).toBe("正在改 forward.py");
    expect(nowText("uv run pytest -q")).toBe("正在运行命令");
    expect(nowText("在等测试跑完")).toBe("在等测试跑完");
    expect(nowText(null)).toBe("");
  });
  test("a summary names what changed first, counts a file once and stops at three kinds", () => {
    const steps = [call("Read", "a.py"), call("Read", "a.py"), call("Bash", "ls"), call("Bash", "ls"), call("Edit", "a.py +1"), call("Grep", "x")];
    expect(workSummary(steps)).toBe("改了 1 个文件、运行 2 条命令、看了 1 个文件");
  });
});

test("each remark starts a step and takes the calls after it", () => {
  const steps = workSteps([tool("t0", call("Read", "a.py")), said("m1", "先跑一遍测试"), tool("t1", call("Bash", "pytest")), tool("t2", call("Bash", "ls"))]);
  expect(steps.map((s) => [s.text, s.said, s.tools.length])).toEqual([
    ["看了 1 个文件", false, 1],
    ["先跑一遍测试", true, 2],
  ]);
});

test("a failed edit changed nothing", () => {
  expect(editedFiles([tool("t", call("Edit", "a.py", { status: "error" }))])).toBe(false);
  expect(editedFiles([tool("t", call("Bash", "ls"), call("Edit", "a.py", { status: "completed" }))])).toBe(true);
});
