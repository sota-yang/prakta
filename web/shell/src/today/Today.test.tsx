import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import { renderApp } from "../test/renderApp";
import { choose, click, left, page, send, type } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const ASK = "待确认：额度页的提示合并吗？";

test("an answer given on the day's page leaves every place that asked", async () => {
  const r = await renderApp("#/");
  cleanup = r.cleanup;
  const card = await screen.findByRole("article", { name: ASK });
  expect(left().getByRole("button", { name: "今天3" })).toBeInTheDocument();
  expect(document.title).toBe("(3) Prakta");
  await click(card.querySelector<HTMLElement>(".acts .pri")!);
  await waitFor(() => expect(screen.queryByRole("article", { name: ASK })).not.toBeInTheDocument());
  expect(await left().findByRole("button", { name: "今天2" })).toBeInTheDocument();
  expect(document.title).toBe("(2) Prakta");
  expect(left().queryByText("额度页的提示合并吗？")).not.toBeInTheDocument();
  expect(r.world.writes.find((w) => w.path.endsWith("/answer"))).toMatchObject({ path: "/api/asks/ask-k-quota/answer", body: { option_index: 0 } });
});

test("a card comes back when its answer did not go through", async () => {
  const r = await renderApp("#/");
  cleanup = r.cleanup;
  const card = await screen.findByRole("article", { name: ASK });
  r.server.use(http.post("*/api/asks/:id/answer", () => HttpResponse.json({ error: { code: "internal", message: "x" } }, { status: 500 })));
  await click(card.querySelector<HTMLElement>(".acts .pri")!);
  expect(await screen.findByText("没答上，请重试")).toBeInTheDocument();
  expect(screen.getByRole("article", { name: ASK })).toBeInTheDocument();
});

test("a draft reply goes out the way the owner left it", async () => {
  const r = await renderApp("#/");
  cleanup = r.cleanup;
  const card = await screen.findByRole("article", { name: "待确认：这样回客户甲？" });
  type(await page().findByRole("textbox", { name: "回复内容，可以直接改" }), "能来，14:30 见。");
  await click(card.querySelector<HTMLElement>(".acts .pri")!);
  await waitFor(() => expect(r.world.writes.map((w) => [w.method, w.path])).toContainEqual(["POST", "/api/asks/ask-work-jia/answer"]));
  expect(r.world.writes[0]).toMatchObject({ method: "PATCH", path: "/api/asks/ask-work-jia", body: { draft: "能来，14:30 见。" } });
});

test("one after another: skipping and answering both go on to the next", async () => {
  const r = await renderApp("#/focus");
  cleanup = r.cleanup;
  expect(await page().findByRole("heading", { name: "修 502" })).toBeInTheDocument();
  await click(page().getByRole("button", { name: "先跳过" }));
  expect(await page().findByRole("heading", { name: "额度页写清楚重置时间" })).toBeInTheDocument();
  await send(page().getByRole("textbox", { name: "或者直接说你的想法" }), "先不合，等明天");
  expect(await page().findByRole("heading", { name: "回客户甲" })).toBeInTheDocument();
  expect(r.world.writes).toContainEqual({ method: "POST", path: "/api/asks/ask-k-quota/answer", body: { text: "先不合，等明天" } });
});

test("a task opens with the Bot, model and strength picked for it", async () => {
  const r = await renderApp("#/", {
    prepare: (world) =>
      world.change("/api/models", {
        models: ["fast-1", "deep-2"].map((id) => ({ id, title: id, source: "demo", usual: id === "deep-2", context_window: null })),
        default_model: "fast-1",
      }),
  });
  cleanup = r.cleanup;
  await choose(page().findByRole("button", { name: "交给 主 Bot" }), /^评审/);
  await choose(page().getByRole("button", { name: /^模型 / }), "deep-2");
  await click(page().getByRole("button", { name: /^模型 deep-2/ }));
  await click(screen.findByRole("button", { name: "高" }));
  await send(page().getByRole("textbox", { name: "要做什么，直接说" }), "看看上周的评审");
  await waitFor(() => expect(window.location.hash).toBe("#/t/k-new-1"));
  expect(r.world.writes[0]).toMatchObject({ path: "/api/tasks", body: { prompt: "看看上周的评审", bot_id: "review", model: "deep-2", effort: "high" } });
  expect(await left().findByText("看看上周的评审")).toBeInTheDocument();
});

test("what could not be sent stays in the box", async () => {
  const r = await renderApp("#/");
  cleanup = r.cleanup;
  const box = await page().findByRole("textbox", { name: "要做什么，直接说" });
  r.server.use(http.post("*/api/tasks", () => HttpResponse.json({ error: { code: "x", message: "模型没连上" } }, { status: 503 })));
  await send(box, "写周报");
  expect(await screen.findByRole("status")).toBeInTheDocument();
  await waitFor(() => expect(box).toHaveValue("写周报"));
});
