import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import type { Agent, Tree } from "../api/types";
import { renderApp } from "../test/renderApp";
import { choose, click, dialog, left, page, type } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, opts?: Parameters<typeof renderApp>[1]) => {
  const r = await renderApp(hash, opts);
  cleanup = r.cleanup;
  return r;
};

describe("menus and boxes", () => {
  test("a menu takes the focus, is walked with the arrows, and gives the focus back", async () => {
    await open("#/t/k-feedback");
    const opener = await page().findByRole("button", { name: "更多操作" });
    opener.focus();
    await click(opener);
    const menu = await screen.findByRole("menu");
    const items = within(menu).getAllByRole("menuitem");
    expect(items[0]).toHaveFocus();
    fireEvent.keyDown(items[0]!, { key: "ArrowUp" });
    expect(items.at(-1)).toHaveFocus();
    fireEvent.keyDown(items.at(-1)!, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
    await click(opener);
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  test("a box to fill in keeps what is wrong in sight, and going elsewhere puts it away", async () => {
    await open("#/t/k-feedback");
    await choose(page().findByRole("button", { name: "更多操作" }), "改名");
    const box = await dialog();
    type(box.getByRole("textbox", { name: "名字" }), "");
    await click(box.getByRole("button", { name: "好" }));
    expect(box.getByText("这一项要填")).toBeInTheDocument();
    act(() => void window.dispatchEvent(new HashChangeEvent("hashchange")));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

test("an address that was cut off or mistyped shows a page, not nothing", async () => {
  await open("#/t/100%");
  expect(await page().findByText("找不到这个任务")).toBeInTheDocument();
});

test("a Bot made in another window opens from the left column", async () => {
  const r = await open("#/new");
  await left().findByRole("button", { name: /评审/ });
  const like = r.world.get<{ items: Agent[] }>("/api/agents").items[0]!;
  const made = { ...like, id: "fresh", name: "新来的", is_owner_assistant: false };
  r.world.set("/api/agents", { items: [...r.world.get<{ items: Agent[] }>("/api/agents").items, made] });
  const tree = r.world.get<Tree>("/api/tree");
  act(() => r.world.emit("tree", "upsert", { ...tree, agents: [...tree.agents, { ...tree.agents[0]!, agent: made }] }));
  await click(left().findByRole("button", { name: /新来的/ }));
  expect(await page().findByRole("button", { name: "「新来的」的更多操作" })).toBeInTheDocument();
});

describe("the left column", () => {
  test("the theme is switched each time it is asked for", async () => {
    await open("#/new");
    const shown = () => document.documentElement.dataset.theme;
    const first = shown();
    for (const again of [false, true, false]) {
      await click(left().getByRole("button", { name: "切换深浅色" }));
      await waitFor(() => expect(shown() === first).toBe(again));
    }
  });

  test("a right click opens the same menu as the page's button", async () => {
    await open("#/new");
    fireEvent.contextMenu(await left().findByRole("button", { name: /^额度页写清楚重置时间/ }));
    const names = within(screen.getByRole("menu")).getAllByRole("menuitem").map((m) => m.textContent);
    expect(names).toEqual(["改名", "置顶", "过程", "交给别的 Bot", "归档"]);
  });

  test("a group stays folded, also after a reload", async () => {
    await open("#/new");
    await click(left().findByRole("button", { name: "收起项目" }));
    expect(left().queryByRole("button", { name: "relaydesk" })).not.toBeInTheDocument();
    cleanup?.();
    await open("#/new");
    expect(await left().findByRole("button", { name: "展开项目" })).toBeInTheDocument();
  });

  test("on a phone it covers the page and closes once something is picked", async () => {
    await open("#/", { width: 390 });
    expect(document.getElementById("app")).toHaveClass("noside");
    await click(page().getByRole("button", { name: "展开左栏" }));
    expect(document.getElementById("app")).not.toHaveClass("noside");
    await click(left().getByRole("button", { name: "新任务" }));
    await waitFor(() => expect(document.getElementById("app")).toHaveClass("noside"));
  });
});

describe("search", () => {
  test("finds conversations, Bots, projects and plugins by name, and Enter opens the first", async () => {
    await open("#/");
    act(() => void fireEvent.keyDown(document, { key: "k", ctrlKey: true }));
    const box = await dialog();
    const input = box.getByRole("textbox", { name: "搜索" });
    type(input, "反馈");
    expect(await box.findByRole("button", { name: /^整理上周的用户反馈/ })).toBeInTheDocument();
    type(input, "github");
    await waitFor(() => expect(box.getAllByRole("button")[0]).toHaveTextContent("GitHub"));
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(window.location.hash).toBe("#/plugins/github_prs"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
