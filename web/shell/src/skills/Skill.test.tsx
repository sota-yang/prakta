import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { click, left, page, visit } from "../test/user";
import { linkedFile } from "./SkillPage";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, prepare?: (world: MockWorld) => void) => {
  const r = await renderApp(hash, { prepare });
  cleanup = r.cleanup;
  return r;
};

const OPS = "#/skills/cs%3Arelaydesk-ops";
const files = () => within(page().getByRole("navigation", { name: "文件" }));

test("every file of a skill is listed and read in its place, and one step back leaves the skill", async () => {
  await open("#/plugins");
  await click(page().findByRole("button", { name: /^relaydesk-ops/ }));
  const steps = window.history.length;
  expect(await page().findByRole("heading", { name: "查一个用户" })).toBeInTheDocument();
  expect(page().queryByText(/^name: relaydesk-ops/)).not.toBeInTheDocument();
  expect(files().getByRole("button", { name: "SKILL.md" })).toHaveAttribute("aria-current", "true");

  await click(files().getByRole("button", { name: "usage.py" }));
  expect(await page().findByText("agents/cs/skills/relaydesk-ops/scripts/usage.py")).toBeInTheDocument();
  await waitFor(() => expect(page().getByRole("article")).toHaveTextContent("from relaydesk import client"));
  expect(window.location.hash).toBe(`${OPS}/scripts%2Fusage.py`);
  expect(window.history.length).toBe(steps);

  await click(page().getByRole("button", { name: "插件" }));
  expect(await page().findByRole("heading", { name: "插件" })).toBeInTheDocument();
});

test("a link to another file of the skill opens that file", async () => {
  await open(OPS, (world) => {
    const main = "/api/skills/cs%3Arelaydesk-ops/files/SKILL.md";
    world.set(main, { ...world.get<object>(main), content: "# 运维\n\n先看[上游](references/upstreams.md)。\n" });
  });
  await click(page().findByRole("link", { name: "上游" }));
  expect(window.location.hash).toBe(`${OPS}/references%2Fupstreams.md`);
});

test("the way back leads to the page a skill or a plugin was opened from", async () => {
  await open("#/b/cs/tools");
  await click(page().findByRole("button", { name: /^relaydesk-ops/ }));
  await click(files().getByRole("button", { name: "upstreams.md" }));
  await click(page().getByRole("button", { name: "relaydesk 客服" }));
  expect(window.location.hash).toBe("#/b/cs/tools");

  await click(page().findByRole("button", { name: "GitHub 的设置" }));
  expect(await page().findByRole("heading", { name: "GitHub" })).toBeInTheDocument();
  await click(page().getByRole("button", { name: "relaydesk 客服" }));
  expect(window.location.hash).toBe("#/b/cs/tools");

  await visit("#/plugins/github_prs");
  await click(page().findByRole("button", { name: "插件" }));
  expect(window.location.hash).toBe("#/plugins");
});

test("a file is corrected as the text it is; one of a plugin is only read", async () => {
  const r = await open(`${OPS}/references%2Fupstreams.md`);
  await click(page().findByRole("button", { name: "编辑" }));
  expect(page().getByRole("button", { name: "保存" })).toBeInTheDocument();
  await click(page().getByRole("button", { name: "取消" }));

  await visit("#/plugins");
  const plugins = r.world.get<{ items: Array<{ id: string; author: string }> }>("/api/skills").items.filter((s) => s.author === "plugin");
  const id = plugins[0]!.id;
  r.world.set(`/api/skills/${encodeURIComponent(id)}/files/SKILL.md`, { path: "SKILL.md", content: "# 历史\n\n怎么读。\n", size: 9, editable: false });
  await visit(`#/skills/${encodeURIComponent(id)}`);
  expect(await page().findByText("怎么读。")).toBeInTheDocument();
  expect(page().queryByRole("button", { name: "编辑" })).not.toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: "文件" })).not.toBeInTheDocument();
});

test("skills stand among the plugins: the written ones on their own, Prakta's with what is included", async () => {
  await open("#/new");
  expect(left().queryByRole("button", { name: "技能" })).not.toBeInTheDocument();
  await click(left().findByRole("button", { name: "插件" }));
  const under = (title: string) => within(page().getByRole("heading", { name: title }).closest(".sect")!.nextElementSibling as HTMLElement);
  expect(await page().findByRole("heading", { name: "技能" })).toBeInTheDocument();
  expect(under("技能").getByRole("button", { name: /^relaydesk-ops/ })).toBeInTheDocument();
  expect(under("技能").queryByRole("button", { name: /^Prakta/ })).not.toBeInTheDocument();
  expect(under("内置").getByRole("button", { name: /^Prakta/ })).toBeInTheDocument();

  await visit(OPS);
  expect(left().getByRole("button", { name: "插件" })).toHaveAttribute("aria-current");
});

test("where a link in a file leads", () => {
  expect(linkedFile("SKILL.md", "bots.md")).toBe("bots.md");
  expect(linkedFile("references/a.md", "../scripts/b%20c.py#x")).toBe("scripts/b c.py");
  expect(linkedFile("SKILL.md", "https://example.com/a.md")).toBeNull();
  expect(linkedFile("SKILL.md", "mailto:a@example.com")).toBeNull();
  expect(linkedFile("SKILL.md", "/a.md")).toBeNull();
});
