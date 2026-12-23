import { describe, expect, test } from "vitest";
import type { Agent, ModelsConfig, QuickTier, Worker, WorkerModel } from "../api/types";
import { botSource, fitEffort, modelLabel, tierOf, tiersWithin, workerDefault, workerSources } from "./modelChoice";

const model = (id: string, over: Partial<WorkerModel> = {}): WorkerModel => ({
  id,
  name: id.toUpperCase(),
  description: "",
  efforts: [],
  default_effort: null,
  tier: null,
  ...over,
});
const worker = (over: Partial<Worker> = {}): Worker => ({ id: "cc", name: "Claude Code", models: [model("a")], ...over }) as Worker;

describe("fitEffort", () => {
  const three = model("a", { efforts: ["low", "medium", "high"] });

  test("keeps the wanted effort when the model takes it", () => {
    expect(fitEffort(three, "medium")).toBe("medium");
  });
  test("goes down to the strongest one below it, or up to the weakest", () => {
    expect(fitEffort(three, "max")).toBe("high");
    expect(fitEffort(model("b", { efforts: ["high", "max"] }), "low")).toBe("high");
  });
  test("with nothing wanted takes the model's default, else a middle one", () => {
    expect(fitEffort({ ...three, default_effort: "high" }, null)).toBe("high");
    expect(fitEffort(three, null)).toBe("medium");
  });
  test("is null for a model that has none", () => {
    expect(fitEffort(model("a"), "high")).toBeNull();
    expect(fitEffort(undefined, "high")).toBeNull();
  });
});

describe("what a coding agent starts with", () => {
  test("its configured model and effort", () => {
    const w = worker({ models: [model("a"), model("b", { efforts: ["low", "high"] })], default_model: "b", default_effort: "low" });
    expect(workerDefault(w)).toEqual({ source: "cc", model: "b", effort: "low" });
  });
  test("a configured model the engine does not list is never offered", () => {
    expect(workerDefault(worker({ default_model: "gone", default_effort: "high" }))).toEqual({ source: "cc", model: "a", effort: null });
  });
  test("its first model without a default; nothing without models", () => {
    expect(workerDefault(worker())).toEqual({ source: "cc", model: "a", effort: null });
    expect(workerDefault(worker({ models: [] }))).toBeNull();
    expect(workerDefault(undefined)).toBeNull();
  });
});

test("only enabled agents with models are offered", () => {
  const list = [worker(), worker({ id: "off", enabled: false }), worker({ id: "empty", models: [] })];
  expect(workerSources(list).map((s) => s.id)).toEqual(["cc"]);
});

test("an assistant's own model is offered even when it is not in the list", () => {
  const s = botSource({ models: [{ id: "x", title: "x", source: "s", usual: false }] } as ModelsConfig, { name: "客服", model: "y" } as Agent);
  expect(s.models.map((m) => m.id)).toEqual(["x", "y"]);
});

test("the label is the model's name and effort, or the id when it is unknown", () => {
  const sources = workerSources([worker({ models: [model("a", { efforts: ["high"] })] })]);
  expect(modelLabel(sources, { source: "cc", model: "a", effort: "high" })).toBe("A · 高");
  expect(modelLabel(sources, { source: "cc", model: "gone", effort: null })).toBe("gone");
  expect(modelLabel(sources, null)).toBe("默认模型");
});

describe("quick tiers", () => {
  const quick: QuickTier[] = [{ tier: "fast", worker: "cc", model: "b", effort: "low", custom: true }];

  test("a value is a tier only when agent, model and effort all match", () => {
    expect(tierOf(quick, { source: "cc", model: "b", effort: "low" })?.tier).toBe("fast");
    expect(tierOf(quick, { source: "cc", model: "b", effort: "high" })).toBeUndefined();
  });
  test("within one agent the owner's choice wins, then the engine's own ranking", () => {
    const source = workerSources([
      worker({ models: [model("a", { tier: "fast" }), model("b"), model("c", { tier: "deep", efforts: ["high"], default_effort: "high" })] }),
    ])[0];
    expect(tiersWithin(source, quick).map((t) => [t.tier, t.model, t.effort])).toEqual([
      ["fast", "b", "low"],
      ["deep", "c", "high"],
    ]);
    expect(tiersWithin(undefined, quick)).toEqual([]);
  });
});
