import { describe, expect, test } from "vitest";
import { searchTarget } from "./searchHits";

const lookups = {
  agentDm: (id: string) => ({ cs: "dm-cs" })[id],
  workerPlugin: (id: string) => ({ cc: "cc-plugin" })[id],
};

describe("search hit targets", () => {
  test.each([
    ["session:w502", { kind: "session", id: "w502" }],
    ["ask:a502", { kind: "ask", id: "a502" }],
    ["agent:cs", { kind: "session", id: "dm-cs" }],
    ["worker:cc", { kind: "view", key: "plug", params: { view: "mine", id: "cc-plugin" } }],
    ["plugin:tg", { kind: "view", key: "plug", params: { view: "mine", id: "tg" } }],
    ["market:m-slack", { kind: "view", key: "plug", params: { view: "market", id: "m-slack" } }],
    ["settings:general", { kind: "view", key: "set", params: { page: "gen" } }],
    ["settings:models", { kind: "view", key: "set", params: { page: "model" } }],
    ["settings:machines", { kind: "view", key: "set", params: { page: "mach" } }],
    ["settings:appearance", { kind: "view", key: "set", params: { page: "look" } }],
    ["settings:skills", { kind: "view", key: "set", params: { page: "skill" } }],
    ["settings:about", { kind: "view", key: "set", params: { page: "about" } }],
    ["new-session", { kind: "view", key: "new" }],
    ["open-overview", { kind: "view", key: "home" }],
    ["open-settings", { kind: "view", key: "set" }],
    ["open-plugins", { kind: "view", key: "plug" }],
  ])("%s", (action, want) => {
    expect(searchTarget(action, lookups)).toEqual(want);
  });

  test.each([
    ["an agent without its own conversation", "agent:review"],
    ["a worker no plugin brings", "worker:noeta"],
    ["an unknown settings page", "settings:nope"],
    ["an unknown action", "open-nowhere"],
    ["an unknown kind", "thing:t1"],
    ["no id", "session:"],
    ["no action", undefined],
  ])("%s has none", (_why, action) => {
    expect(searchTarget(action, lookups)).toBeNull();
  });
});
