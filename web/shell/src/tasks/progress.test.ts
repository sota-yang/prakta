import { expect, test } from "vitest";
import type { Ask, Task } from "../api/types";
import { asksInChats, byUrgency, questionLine } from "./progress";

const task = (id: string, over: Partial<Task>) => ({ id, updated_at: "2026-12-23T00:00:00Z", state: "done", seen: true, pinned: false, ...over }) as Task;

test("a question's first line loses its marks", () => {
  expect(questionLine("\n## **合并** `PR 41` 吗？\n1. 细节")).toBe("合并 PR 41 吗？");
});

test("what needs the owner comes first; within a group the latest", () => {
  const rows = [
    task("old", {}),
    task("running", { state: "running" }),
    task("new", { seen: false }),
    task("waiting", { state: "waiting" }),
    task("late", { updated_at: "2026-12-23T01:00:00Z" }),
    task("pinned", { pinned: true }),
  ];
  expect(rows.sort(byUrgency).map((t) => t.id)).toEqual(["pinned", "waiting", "new", "running", "late", "old"]);
});

test("a question from a chat belongs to its Bot, one from a task to the task", () => {
  const chain = [{ kind: "person", id: "p" }, { kind: "agent", id: "cs" }] as Ask["chain"];
  const asks = [{ id: "a", thing_id: "t1", chain }, { id: "b", thing_id: "x", chain }, { id: "c", thing_id: null, chain: [] }] as unknown as Ask[];
  expect([...asksInChats(asks, [task("t1", {})])].map(([bot, list]) => [bot, list.map((a) => a.id)])).toEqual([["cs", ["b"]]]);
});
