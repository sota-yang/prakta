import { describe, expect, test } from "vitest";
import type { Plugin } from "../api/types";
import { readManifest } from "./manifest";
import { noContent, problemOf, stateOf } from "./state";

describe("the manifest in the workshop's box", () => {
  const problem = (value: unknown) => {
    const read = readManifest(typeof value === "string" ? value : JSON.stringify(value));
    return "problem" in read ? read.problem : null;
  };

  test("a sound one is taken", () => {
    expect(
      problem({
        name: "weather",
        settings: [{ key: "city", title: "城市", type: "string" }],
        views: [{ name: "today", title: "天气", places: ["home"] }],
        brings: { skills: ["weather"] },
      }),
    ).toBeNull();
  });

  test("a wrong one says what is wrong with it", () => {
    expect(problem("{")).toContain("格式不对");
    expect(problem([])).toContain("大括号");
    expect(problem({ name: "Weather" })).toContain("name");
    expect(problem({ name: "w", views: {} })).toBe("views 要写成一个列表");
    expect(problem({ name: "w", actions: [{ name: "go" }] })).toContain("title");
    expect(problem({ name: "w", settings: [null] })).toContain("key");
    expect(problem({ name: "w", settings: [{ key: "c", title: "城市", type: "map" }] })).toBe("c 的 type 不认识");
    expect(problem({ name: "w", settings: [{ key: "c", title: "城市", type: "choice" }] })).toBe("c 的 options 每一项都要有 value 和 label");
    expect(problem({ name: "w", brings: [] })).toContain("brings");
    // What a page could not draw, whatever half-written thing stands there.
    for (const part of [
      { settings: [{ key: "c", title: "城市", type: "choice", options: ["快", "慢"] }] },
      { views: [{ name: "v", title: "天气", places: "home" }] },
      { abilities: "看天气" },
      { icon: 5 },
      { actions: [{ name: "go", title: "去", by: "owner" }] },
      { brings: { openers: {} } },
      { brings: { openers: [{ name: "o", title: "图" }] } },
    ]) {
      expect(problem({ name: "w", ...part })).toMatch(/[\u4e00-\u9fff]/);
    }
  });
});

test("a plugin is connected only when all it needs is filled in", () => {
  const plugin = (over: Partial<Plugin>) => ({ enabled: true, ...over }) as Plugin;
  expect(stateOf(plugin({}))).toBe("on");
  expect(stateOf(plugin({ enabled: false, error: true }))).toBe("off");
  expect(stateOf(plugin({ needs_configuration: true, error: true }))).toBe("off");
  expect(stateOf(plugin({ error: true }))).toBe("problem");
  expect(problemOf(plugin({ error: true, sub: "Traceback" }))).toBe("没能启动");
  expect(problemOf(plugin({ error: true, sub: "令牌过期了" }))).toBe("令牌过期了");
});

test("a view without content says why in one sentence", () => {
  expect(noContent("要先登录。\nTraceback …")).toBe("没取到内容：要先登录。");
  expect(noContent(null)).toBe("没取到内容。");
});
