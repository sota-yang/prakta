import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import type { ModelsConfig, Plugin, PluginSettings } from "../api/types";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { beside, click, page, send, type } from "../test/user";
import { factOf, nameIn, withFact } from "./facts";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

/** A new instance: nothing is connected, nothing was said. */
function empty(world: MockWorld) {
  world.change<ModelsConfig>("/api/models", { models: [], sources: [], default_model: "", default_picked: false });
  world.set("/api/tasks", { items: [], next_cursor: null });
  world.set("/api/sessions", { items: [] });
  world.change("/api/owner/profile", { body_md: "" });
}

const three: Partial<ModelsConfig> = {
  models: ["a-1", "b-2", "c-3"].map((id) => ({ id, title: id, source: "model_relay", usual: false, context_window: null })),
  sources: [{ id: "model_relay", title: "模型中转站", plugin_id: "model_relay", icon: "relay", error: null, model_count: 3 }],
};

test("a new instance asks for an address and a key, then which model, then the Bot takes over", async () => {
  const r = await renderApp("#/", { prepare: empty });
  cleanup = r.cleanup;
  expect(await page().findByRole("heading", { name: "先给它接上模型" })).toBeInTheDocument();
  await click(page().findByRole("button", { name: "接上" }));
  expect(await page().findAllByText("这一项要填")).not.toHaveLength(0);
  expect(r.world.writes).toEqual([]);

  const settings = r.world.get<PluginSettings>("/api/plugins/model_relay/settings");
  for (const f of [...settings.fields!, ...settings.secret_fields!].filter((x) => x.required)) {
    type(page().getByLabelText(new RegExp(`^${f.title}`)), String(f.key).includes("key") ? "sk-1" : "http://relay.example/v1");
  }
  r.server.use(http.post("*/api/models/refresh", () => HttpResponse.json(r.world.change("/api/models", three) as never)));
  await click(page().getByRole("button", { name: "接上" }));
  expect(await page().findByRole("heading", { name: "接好了，先用哪个模型？" })).toBeInTheDocument();
  expect(r.world.get<Plugin>("/api/plugins/model_relay").enabled).toBe(true);

  r.server.use(http.put("*/api/models/default", () => HttpResponse.json(r.world.change("/api/models", { default_model: "b-2", default_picked: true }) as never)));
  await click(page().getByRole("radio", { name: "b-2" }));
  await click(page().getByRole("button", { name: "就用它" }));

  await send(await page().findByRole("textbox", { name: /^比如/ }), "叫我小林");
  expect(await beside().findByText(/怎么称呼：小林/)).toBeInTheDocument();
  await click(page().getByRole("button", { name: "跳过" }));
  expect(r.world.get<{ body_md: string }>("/api/owner/profile").body_md).toBe("# 关于主人\n\n- 怎么称呼：小林\n");
  expect(await page().findByText("这些你在用吗？接上我就能帮你看着。")).toBeInTheDocument();
});

test("a source that answers without models says why, and keeps what was typed", async () => {
  const r = await renderApp("#/", { prepare: empty });
  cleanup = r.cleanup;
  const settings = r.world.get<PluginSettings>("/api/plugins/model_relay/settings");
  await page().findByRole("button", { name: "接上" });
  for (const f of [...settings.fields!, ...settings.secret_fields!].filter((x) => x.required)) {
    type(page().getByLabelText(new RegExp(`^${f.title}`)), "http://relay.example");
  }
  const failed = { sources: [{ ...three.sources![0]!, error: "密钥不对", model_count: 0 }] };
  r.server.use(http.post("*/api/models/refresh", () => HttpResponse.json(r.world.change("/api/models", failed) as never)));
  await click(page().getByRole("button", { name: "接上" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("没接上：密钥不对");
  await waitFor(() => expect(page().getAllByDisplayValue("http://relay.example")).not.toHaveLength(0));
});

test("each answer is one line in the owner's file, and the rest of it stays", () => {
  const doc = "# 我\n\n别删这句。\n";
  const once = withFact(doc, "习惯", "先说结论\n回复短一点");
  expect(once).toBe("# 我\n\n别删这句。\n\n- 习惯：先说结论；回复短一点\n");
  expect(factOf(once, "习惯")).toBe("先说结论；回复短一点");
  expect(withFact(once, "习惯", "$1 直接说")).toContain("- 习惯：$1 直接说\n");
  expect(["叫我小林。", "你就叫我老戴吧", "我是林一", "小林"].map(nameIn)).toEqual(["小林", "老戴", "林一", "小林"]);
});
