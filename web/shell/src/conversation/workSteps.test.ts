import { describe, expect, test } from "vitest";
import type { SessionEntry, ToolCall } from "../api/types";
import { nowText, stepText, workKind, workSteps, workSummary } from "./workSteps";

const call = (name: string, arg = "", over: Partial<ToolCall> = {}): ToolCall => ({ name, arg, ...over }) as ToolCall;
const tool = (id: string, ...tools: ToolCall[]): SessionEntry => ({ id, kind: "tool", tools }) as unknown as SessionEntry;
const said = (id: string, text: string): SessionEntry => ({ id, kind: "message", text }) as unknown as SessionEntry;

test("each engine's tool names mean the same kind of work", () => {
  expect(["Edit", "MultiEdit", "apply_patch", "write_file"].map(workKind)).toEqual(["edit", "edit", "edit", "edit"]);
  expect(["Bash", "shell", "exec_command"].map(workKind)).toEqual(["run", "run", "run"]);
  expect(["Read", "Grep", "WebFetch", "TodoWrite", "Task"].map(workKind)).toEqual(["read", "search", "web", "plan", "delegate"]);
  expect(["start_worker", "hand_over", "mystery"].map(workKind)).toEqual(["start_worker", "hand_over", "other"]);
});

describe("in words", () => {
  test("a file is named without its folder or change count", () => {
    expect(stepText(call("Edit", "relay/forward.py +12 −3"))).toBe("修改 forward.py");
    expect(stepText(call("Edit", "relay/forward.py"), true)).toBe("正在修改 forward.py");
    expect(stepText(call("Bash", "uv run pytest"), true)).toBe("正在执行命令");
  });
  test("what the server says a run is doing: a tool, a command, or a sentence", () => {
    expect(nowText("Edit relay/forward.py")).toBe("正在修改 forward.py");
    expect(nowText("uv run pytest -q")).toBe("正在执行命令");
    expect(nowText("start_worker 重试改成退避")).toBe("正在派 Worker");
    expect(nowText("在等测试跑完")).toBe("在等测试跑完");
    expect(nowText(null)).toBe("");
  });
  test("a summary names what changed first, counts a file once and stops at three kinds", () => {
    const steps = [call("Read", "a.py"), call("Read", "a.py"), call("Bash", "ls"), call("Bash", "ls"), call("Edit", "a.py +1"), call("Grep", "x")];
    expect(workSummary(steps)).toBe("修改 1 个文件、执行 2 条命令、读取 1 个文件");
    expect(workSummary([call("check_progress"), call("start_worker", "x"), call("start_worker", "y")])).toBe("派 2 个 Worker、看 1 次进展");
  });
});

test("each remark starts a step and takes the calls after it", () => {
  const steps = workSteps([tool("t0", call("Read", "a.py")), said("m1", "先跑一遍测试"), tool("t1", call("Bash", "pytest")), tool("t2", call("Bash", "ls"))]);
  expect(steps.map((s) => [s.text, s.said, s.tools.length])).toEqual([
    ["读取 1 个文件", false, 1],
    ["先跑一遍测试", true, 2],
  ]);
});
