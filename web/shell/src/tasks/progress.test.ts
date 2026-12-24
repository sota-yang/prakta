import { expect, test } from "vitest";
import type { Ask, Task } from "../api/types";
import { asksInChats, byStart, questionLine } from "./progress";

const task = (id: string, over: Partial<Task>) => ({ id, started_at: "2026-12-23T00:00:00Z", state: "done", seen: true, pinned: false, ...over }) as Task;

test("a question's first line loses its marks", () => {
  expect(questionLine("\n## **合并** `PR 41` 吗？\n1. 细节")).toBe("合并 PR 41 吗？");
});

test("pinned and waiting ones come first; the others stay in the order they were started", () => {
  const at = (hour: number) => ({ started_at: `2026-12-23T0${hour}:00:00Z` });
  const rows = [
    task("first", at(1)),
    task("waiting", { ...at(0), state: "waiting" }),
    task("running", { ...at(2), state: "running" }),
    task("unseen", { ...at(3), seen: false }),
    task("last", at(4)),
    task("pinned", { ...at(0), pinned: true }),
  ];
  expect(rows.sort(byStart).map((t) => t.id)).toEqual(["pinned", "waiting", "last", "unseen", "running", "first"]);
});

test("a question from a chat belongs to its Bot, one from a task to the task", () => {
  const chain = [{ kind: "person", id: "p" }, { kind: "agent", id: "cs" }] as Ask["chain"];
  const asks = [{ id: "a", thing_id: "t1", chain }, { id: "b", thing_id: "x", chain }, { id: "c", thing_id: null, chain: [] }] as unknown as Ask[];
  expect([...asksInChats(asks, [task("t1", {})])].map(([bot, list]) => [bot, list.map((a) => a.id)])).toEqual([["cs", ["b"]]]);
});
