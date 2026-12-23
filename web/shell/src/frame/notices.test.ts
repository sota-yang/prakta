import { expect, test } from "vitest";
import type { Ask, Task } from "../api/types";
import { isQuiet, newNotices } from "./notices";

const ask = (id: string, over: Partial<Ask> = {}) => ({ id, question: "**合并**吗？\n细节", title: "", ...over }) as Ask;
const task = (id: string, over: Partial<Task> = {}) => ({ id, title: id, state: "done", seen: false, ...over }) as Task;

test("a question is told once; a task when it ends while watched", () => {
  const before = { asks: new Set(["old"]), tasks: new Map<string, Task["state"]>([["a", "running"], ["b", "done"], ["c", "waiting"]]) };
  const told = newNotices(
    before,
    [ask("old"), ask("new", { thing_id: "a", urgent: true }), ask("chat")],
    [task("a"), task("b"), task("c", { seen: true }), task("d")],
  );
  expect(told.map((n) => [n.tag, n.title, n.body, n.to, n.urgent])).toEqual([
    ["new", "有事等你定", "合并吗？", "t/a", true],
    ["chat", "有事等你定", "合并吗？", "focus", false],
    ["a:done", "a", "做完了", "t/a", false],
  ]);
});

test("quiet hours may pass midnight", () => {
  const night = { on: true, from: "23:00", to: "08:00" };
  expect(["22:59", "23:00", "03:00", "07:59", "08:00"].map((t) => isQuiet(night, t))).toEqual([false, true, true, true, false]);
  expect(isQuiet({ on: true, from: "12:00", to: "14:00" }, "13:00")).toBe(true);
  expect(isQuiet({ ...night, on: false }, "03:00")).toBe(false);
  expect(isQuiet({ on: true, from: "08:00", to: "08:00" }, "08:00")).toBe(false);
});
