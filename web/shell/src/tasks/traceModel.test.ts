import { expect, test } from "vitest";
import type { CallContext, TraceStep } from "../api/types";
import { partGroups, tookText, traceTree } from "./traceModel";

const step = (id: string, kind: TraceStep["kind"], parent: string | null = null, state: TraceStep["state"] = "done"): TraceStep => ({
  id,
  parent,
  kind,
  state,
  at: "2026-12-25T06:00:00Z",
  seconds: 1,
  name: "",
  text: "",
  actor: null,
  tokens: null,
  session_id: null,
});

const steps = [
  step("ask", "message"),
  step("m1", "model"),
  step("t1", "tool", "m1"),
  step("w", "worker", "t1"),
  step("w-t", "tool", "w", "failed"),
  step("m2", "model"),
  step("t2", "tool", "m2"),
];

test("steps stand under what they are part of, calls are numbered, failures are counted upwards", () => {
  const [ask, first, second] = traceTree(steps);
  expect(ask?.step.id).toBe("ask");
  expect([first?.number, first?.failures, second?.number, second?.failures]).toEqual([1, 1, 2, 0]);
  expect(first?.under[0]?.under[0]?.under.map((n) => n.step.id)).toEqual(["w-t"]);
});

test("only failures leaves the failed steps and what they are part of, under their own numbers", () => {
  const failed = traceTree([...steps, step("m3", "model", null, "failed")], true);
  expect(failed.map((n) => [n.step.id, n.number])).toEqual([
    ["m1", 1],
    ["m3", 3],
  ]);
  expect(failed[0]?.under[0]?.under[0]?.under).toHaveLength(1);
});

test("a time is as exact as it is worth", () => {
  expect([0.04, 0.32, 9.97, 59.6, 185, 3600, 5460, null].map(tookText)).toEqual(["0 秒", "0.3 秒", "10 秒", "1 分", "3 分 5 秒", "1 小时", "1 小时 31 分", ""]);
});

test("a context is summed by kind, the largest first", () => {
  const part = (kind: CallContext["parts"][number]["kind"], tokens: number) => ({ kind, tokens, name: "", text: "", cut: false });
  const groups = partGroups([part("tools", 300), part("results", 200), part("memory", 50), part("results", 250)]);
  expect(groups.map((g) => [g.kind, g.tokens, g.parts.length])).toEqual([
    ["results", 450, 2],
    ["tools", 300, 1],
    ["memory", 50, 1],
  ]);
});
