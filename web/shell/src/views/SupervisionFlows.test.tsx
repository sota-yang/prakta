import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { SessionEntry, Tree } from "../api/types";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
  vi.restoreAllMocks();
});

const mainPane = () => document.querySelector<HTMLElement>('[data-pane="main"]') ?? document.body;
const W502_ASK = "合并 PR #41 并部署？";
const R502_FIRST = /看一遍 fix-502 上的改动/;

/** fix-502 with a second run: `r502` just started, `w502` (on screen first) finished. */
function treeWithSecondRun(base: Tree): Tree {
  const projects = structuredClone(base.projects);
  const b = projects.find((p) => p.project.id === "relaydesk")!.branches.find((x) => x.name === "fix-502")!;
  const first = b.session!;
  const started = { ...first, id: "r502", title: "复查 502", status: "running" as const };
  b.sessions = [started, { ...first, title: "修 502", status: "done" as const }];
  b.session = started;
  return { ...base, projects };
}

const switcher = () => within(mainPane()).findByRole("tablist", { name: "这个分支上的对话" });

describe("which conversation of a workspace is on screen", () => {
  test("a run starting in the workspace does not replace the one on screen", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    expect(await within(mainPane()).findByText(W502_ASK)).toBeInTheDocument();

    const tree = treeWithSecondRun(r.world.db.tree);
    r.server.use(http.get("*/api/tree", () => HttpResponse.json(tree)));
    await act(() => r.client.invalidateQueries({ queryKey: ["tree"] }));

    const bar = await switcher();
    expect(await within(bar).findByRole("tab", { name: /修 502/ })).toHaveAttribute("aria-selected", "true");
    expect(within(mainPane()).getByText(W502_ASK)).toBeInTheDocument();
    expect(within(mainPane()).queryByText(R502_FIRST)).toBeNull();
    expect(window.location.hash).toBe("#/w/relaydesk/fix-502");

    // An explicit choice switches and is written to the URL.
    fireEvent.click(within(bar).getByRole("tab", { name: /复查 502/ }));
    await waitFor(() => expect(window.location.hash).toBe("#/w/relaydesk/fix-502?session=r502"));
    expect(await within(mainPane()).findByText(R502_FIRST)).toBeInTheDocument();
  });

  test("?session= survives a reload", async () => {
    const r = renderApp("#/w/relaydesk/fix-502?session=w502", { width: 1440 });
    cleanup = r.cleanup;
    const tree = treeWithSecondRun(r.world.db.tree);
    r.server.use(http.get("*/api/tree", () => HttpResponse.json(tree)));
    expect(await within(mainPane()).findByText(W502_ASK)).toBeInTheDocument();
    expect(await within(await switcher()).findByRole("tab", { name: /修 502/ })).toHaveAttribute("aria-selected", "true");
    expect(window.location.hash).toBe("#/w/relaydesk/fix-502?session=w502");
  });
});

describe("stopping a worker that waits on a question", () => {
  async function openWaiting() {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    const stops: string[] = [];
    r.server.events.on("request:start", ({ request }) => {
      const path = new URL(request.url).pathname;
      if (request.method === "POST" && path.endsWith("/stop")) stops.push(path);
    });
    expect(await within(mainPane()).findByText(W502_ASK)).toBeInTheDocument();
    const stop = async () => {
      fireEvent.click(within(mainPane()).getByRole("button", { name: "更多操作" }));
      fireEvent.click(await screen.findByRole("menuitem", { name: "停止" }));
    };
    return { stops, stop };
  }

  test("declining the open-question confirmation keeps the run", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const { stops, stop } = await openWaiting();
    await stop();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm.mock.calls[0]![0]).toContain("还有问题没回答");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(stops).toEqual([]);
  });

  test("accepting it stops the run through the stop endpoint", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const { stops, stop } = await openWaiting();
    await stop();
    expect(confirm).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(stops).toEqual(["/api/sessions/w502/stop"]));
    expect(await screen.findByText("已停止")).toBeInTheDocument();
    fireEvent.click(within(mainPane()).getByRole("button", { name: "更多操作" }));
    await screen.findByRole("menu");
    expect(screen.queryByRole("menuitem", { name: "停止" })).toBeNull();
  });
});

describe("long conversations", () => {
  const message = (n: number): SessionEntry => ({
    id: `cs-user1#${n}`,
    seq: n,
    at: "2026-12-16T12:38:00+08:00",
    speaker: n % 2 ? { kind: "person", id: "p:user1", name: "@user1" } : { kind: "agent", id: "cs", name: "relaydesk 客服" },
    kind: "message",
    text: `第 ${n} 条`,
    session_id: "cs-user1",
  });

  test("更早的消息 prepends the page before the newest one and keeps the reading position", async () => {
    const r = renderApp("#/s/cs-user1", { width: 1440 });
    cleanup = r.cleanup;
    r.world.db.entries.set(
      "cs-user1",
      Array.from({ length: 250 }, (_, i) => message(i + 1)),
    );
    const befores: Array<string | null> = [];
    r.server.events.on("request:start", ({ request }) => {
      const url = new URL(request.url);
      if (url.pathname === "/api/sessions/cs-user1/entries") befores.push(url.searchParams.get("before"));
    });

    expect(await within(mainPane()).findByText("第 250 条")).toBeInTheDocument();
    expect(within(mainPane()).getByText("第 51 条")).toBeInTheDocument();
    expect(within(mainPane()).queryByText("第 50 条")).toBeNull();

    // jsdom has no layout: height follows the rendered entries, 20px each.
    const body = mainPane().querySelector<HTMLElement>(".body .col")!.parentElement!;
    let top = 0;
    Object.defineProperty(body, "scrollHeight", {
      configurable: true,
      get: () => (body.textContent?.match(/第 \d+ 条/g)?.length ?? 0) * 20,
    });
    Object.defineProperty(body, "clientHeight", { configurable: true, value: 600 });
    Object.defineProperty(body, "scrollTop", { configurable: true, get: () => top, set: (v: number) => (top = v) });
    fireEvent.scroll(body);

    fireEvent.click(within(mainPane()).getByRole("button", { name: "更早的消息" }));
    expect(await within(mainPane()).findByText("第 1 条")).toBeInTheDocument();
    expect(befores).toContain("51");
    expect(top).toBe(50 * 20);
    // The first page is the session's start: nothing older to offer.
    expect(within(mainPane()).queryByRole("button", { name: "更早的消息" })).toBeNull();
  });

  test("a short conversation offers no loader", async () => {
    const r = renderApp("#/s/cs-user1", { width: 1440 });
    cleanup = r.cleanup;
    expect(await within(mainPane()).findByText("充值之后多久到账")).toBeInTheDocument();
    expect(within(mainPane()).queryByRole("button", { name: "更早的消息" })).toBeNull();
  });
});
