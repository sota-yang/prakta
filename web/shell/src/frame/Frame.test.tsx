import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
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

describe("the left column", () => {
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
