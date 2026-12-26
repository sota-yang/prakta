import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import type { ModelsConfig } from "../api/types";
import { renderApp } from "../test/renderApp";
import { choose, click, dialog, left, page, retype, type, visit } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, opts?: Parameters<typeof renderApp>[1]) => {
  const r = await renderApp(hash, opts);
  cleanup = r.cleanup;
  return r;
};

test("who the owner is and where they are is saved when the box is left", async () => {
  const r = await open("#/set");
  // One part is retyped; the others stay as they are.
  retype(await page().findByRole("textbox", { name: "用词" }), "叫我小林");
  await waitFor(() =>
    expect(r.world.writes).toContainEqual({
      method: "PUT",
      path: "/api/owner/profile",
      body: { content: expect.stringMatching(/^## 怎么跟他说\n[^]+## 用词\n叫我小林\n$/) as string },
    }),
  );
  await click(page().getByRole("button", { name: /^时区：/ }));
  await click(screen.getByRole("menuitem", { name: /Europe\/London/ }));
  await waitFor(() => expect(r.world.writes).toContainEqual({ method: "PUT", path: "/api/settings/general", body: { timezone: "Europe/London" } }));
  expect(await page().findByRole("button", { name: /GMT$|GMT\+0|GMT\+1/ })).toBeInTheDocument();
});

test("the default model and the ones that stand first in every list", async () => {
  const models = Array.from({ length: 30 }, (_, i) => ({ id: `m-${i}`, title: `m-${i}`, source: "demo", usual: i === 7, context_window: null, context_window_from: null }));
  const r = await open("#/set/model", { prepare: (world) => world.change<ModelsConfig>("/api/models", { models, default_model: "m-0" }) });
  let body: unknown;
  r.server.use(
    http.put("*/api/models/default", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(r.world.change<ModelsConfig>("/api/models", { default_model: "m-7" }));
    }),
  );
  await choose(page().findByRole("button", { name: "模型 m-0，推理强度中" }), "m-7");
  await waitFor(() => expect(body).toEqual({ model: "m-7" }));
  expect(await page().findByRole("button", { name: "模型 m-7，推理强度中" })).toBeInTheDocument();
  // Only so many are listed; the others are found by typing.
  expect(page().queryByText("m-29")).not.toBeInTheDocument();
});

test("theme and movement follow what is picked", async () => {
  const r = await open("#/set/look");
  await click(page().findByRole("button", { name: "深色" }));
  await waitFor(() => expect(document.documentElement).toHaveAttribute("data-theme", "dark"));
  await click(page().getByRole("switch"));
  await waitFor(() => expect(document.documentElement).toHaveClass("still"));
  expect(r.world.writes.map((w) => w.body)).toEqual([{ theme: "dark" }, { movement: false }]);
  await click(left().getByRole("button", { name: "切换深浅色" }));
  await waitFor(() => expect(document.documentElement).toHaveAttribute("data-theme", "light"));
});

test("quiet hours are a switch and two times", async () => {
  const r = await open("#/set/note");
  retype(await page().findByLabelText("结束时间"), "09:00");
  await waitFor(() => expect(r.world.writes).toEqual([{ method: "PUT", path: "/api/settings/general", body: { quiet_hours: { to: "09:00" } } }]));
  await click(page().getByRole("switch", { name: "夜间免打扰" }));
  await waitFor(() => expect(r.world.writes.at(-1)!.body).toEqual({ quiet_hours: { on: false } }));
});

test("a machine is joined with one command that names an address it can reach", async () => {
  const r = await open("#/set/machine");
  await click(page().findByRole("button", { name: "添加机器" }));
  r.server.use(http.post("*/api/machines", () => HttpResponse.json({ ...r.world.get<{ items: object[] }>("/api/machines").items[0], id: "m-new", join_token: "pjoin_1" }, { status: 201 })));
  const address = page().getByRole("textbox");
  retype(address, "http://localhost:7820");
  const make = () => page().getByRole("button", { name: /命令/ });
  expect(make()).toBeDisabled();
  retype(address, "http://prakta.example:7820");
  await click(make());
  expect(await page().findByText(/prakta-machine install --server http:\/\/prakta\.example:7820 --token pjoin_1/)).toBeInTheDocument();
});

test("how many tokens a model takes is entered where nobody else says it", async () => {
  const model = (id: string, context_window: number | null, context_window_from: "list" | "source" | null) => ({ id, title: id, source: "demo", usual: false, context_window, context_window_from });
  const models = [model("known", 200_000, "list"), model("told", 400_000, "source"), model("silent", null, null)];
  const r = await open("#/set/model", { prepare: (world) => world.change<ModelsConfig>("/api/models", { models, default_model: "known" }) });
  expect(await page().findByText("上下文 20 万")).toBeInTheDocument();
  expect(page().queryByRole("button", { name: /^known：/ })).not.toBeInTheDocument();
  expect(page().getByRole("button", { name: "told：上下文 40 万" })).toBeInTheDocument();

  const enter = async (opener: string, value: string) => {
    await click(page().findByRole("button", { name: opener }));
    type((await dialog()).getByRole("textbox", { name: "长度" }), value);
    await click((await dialog()).getByRole("button", { name: "保存" }));
  };
  await enter("silent：设置上下文", "很长");
  expect(await (await dialog()).findByText(/^请填写数字/)).toBeInTheDocument();
  type((await dialog()).getByRole("textbox", { name: "长度" }), "1M");
  await click((await dialog()).getByRole("button", { name: "保存" }));
  await enter("silent：上下文 100 万", "");
  expect(await page().findByRole("button", { name: "silent：设置上下文" })).toBeInTheDocument();
  expect(r.world.writes.map((w) => w.body)).toEqual([
    { model: "silent", tokens: 1_000_000 },
    { model: "silent", tokens: null },
  ]);
});

test("usage by day, as bars and as a table; versions and backups", async () => {
  await open("#/set/usage");
  const days = await page().findAllByRole("listitem");
  await click(page().getByRole("button", { name: "表" }));
  expect(page().getAllByText(/^\d+ 月 \d+ 日$/)).toHaveLength(days.length - 1);
  await visit("#/set/about");
  expect(await page().findByText(/备份/, { selector: "h2, h3" })).toBeInTheDocument();
});

test("signing out ends this browser's session and asks for the token again", async () => {
  const r = await open("#/set/about");
  await click(page().findByRole("button", { name: "退出" }));
  expect(r.world.writes).toEqual([]);
  await click((await dialog()).getByRole("button", { name: "退出" }));
  expect(await screen.findByLabelText("登录令牌")).toBeInTheDocument();
  expect(r.world.writes).toEqual([{ method: "POST", path: "/api/auth/logout", body: {} }]);
});
