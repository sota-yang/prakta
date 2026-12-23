import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import { qk } from "../api/liveCache";
import type { Session } from "../api/types";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
  Reflect.deleteProperty(document, "visibilityState");
  Reflect.deleteProperty(window, "Notification");
  localStorage.clear();
});

const side = () => screen.getByRole("complementary", { name: "侧栏" });
const row = (title: string) => within(side()).getByText(title, { selector: ".convtitle" }).closest<HTMLElement>(".conv")!;

async function boot(hash: string) {
  const r = renderApp(hash);
  cleanup = r.cleanup;
  await waitFor(() => expect(within(side()).getByText("我的助理")).toBeInTheDocument());
  return r;
}

function readCalls(r: Awaited<ReturnType<typeof boot>>) {
  const calls: Array<[string, unknown]> = [];
  r.server.events.on("request:start", ({ request }) => {
    const m = /\/api\/sessions\/([^/]+)\/read$/.exec(new URL(request.url).pathname);
    if (request.method === "POST" && m) void request.clone().json().then((b) => calls.push([m[1]!, b]));
  });
  return calls;
}

describe("read state", () => {
  test("a conversation shown on screen is marked read; 标为未读 keeps it bold until reopened", async () => {
    const r = await boot("#/");
    const calls = readCalls(r);
    await waitFor(() => expect(row("@user1")).toHaveClass("unread"));

    fireEvent.click(within(side()).getByText("@user1"));
    await waitFor(() => expect(calls).toEqual([["cs-user1", { read: true }]]));
    await waitFor(() => expect(row("@user1")).not.toHaveClass("unread"));

    fireEvent.contextMenu(row("@user1"));
    fireEvent.click(await screen.findByRole("menuitem", { name: "标为未读" }));
    await waitFor(() => expect(row("@user1")).toHaveClass("unread"));
    expect(calls).toEqual([
      ["cs-user1", { read: true }],
      ["cs-user1", { read: false }],
    ]);

    // Reopened after looking elsewhere, it is read again.
    fireEvent.click(within(side()).getByRole("button", { name: "新对话" }));
    fireEvent.click(within(side()).getByText("@user1"));
    await waitFor(() => expect(calls).toHaveLength(3));
    await waitFor(() => expect(row("@user1")).not.toHaveClass("unread"));
  });

  test("activity in a conversation that is not on screen turns its row bold", async () => {
    const r = await boot("#/");
    await waitFor(() => expect(row("@user2")).not.toHaveClass("unread"));
    // The live socket is off in tests: hand the server's next tree to the cache.
    act(() => {
      r.world.db.updateSession("cs-user2", { status: "idle" });
      r.world.db.publishDerived();
      r.client.setQueryData(qk.tree, r.world.db.tree);
    });
    await waitFor(() => expect(row("@user2")).toHaveClass("unread"));
  });
});

/** A live `sessions` upsert moving one session to `status` (query notifications flush async). */
function setStatus(r: Awaited<ReturnType<typeof boot>>, id: string) {
  return (status: Session["status"]) =>
    act(async () => {
      r.client.setQueryData<{ items: Session[] }>(qk.sessions, (d) =>
        d ? { items: d.items.map((s) => (s.id === id ? { ...s, status } : s)) } : d,
      );
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
}

describe("browser notifications", () => {
  class FakeNotification {
    static permission: NotificationPermission = "granted";
    static shown: FakeNotification[] = [];
    onclick: (() => void) | null = null;
    constructor(
      public title: string,
      public options: NotificationOptions,
    ) {
      FakeNotification.shown.push(this);
    }
    close() {}
  }

  test("a run that ends while the page is hidden notifies once; clicking opens it", async () => {
    FakeNotification.shown = [];
    Object.defineProperty(window, "Notification", { configurable: true, value: FakeNotification });
    const r = await boot("#/");
    await waitFor(() => expect(r.client.getQueryData(qk.sessions)).toBeDefined());
    // Let the shell render the index once, so the watcher has a baseline.
    await act(async () => {});
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });

    const finish = setStatus(r, "wrewrite");
    await finish("done");
    expect(FakeNotification.shown.map((n) => [n.title, n.options.body])).toEqual([["搭新服务的骨架", "Claude Code 已完成"]]);
    // The same state again is no news.
    await finish("done");
    expect(FakeNotification.shown).toHaveLength(1);

    act(() => FakeNotification.shown[0]!.onclick?.());
    await waitFor(() => expect(window.location.hash).toBe("#/w/prakta/skeleton?session=wrewrite"));
  });

  test("nothing fires while the page is visible or when turned off here", async () => {
    FakeNotification.shown = [];
    Object.defineProperty(window, "Notification", { configurable: true, value: FakeNotification });
    const r = await boot("#/");
    await waitFor(() => expect(r.client.getQueryData(qk.sessions)).toBeDefined());
    // Let the shell render the index once, so the watcher has a baseline.
    await act(async () => {});
    const set = setStatus(r, "wrewrite");
    await set("failed");
    expect(FakeNotification.shown).toHaveLength(0);

    localStorage.setItem("prakta-notify", "off");
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    await set("running");
    await set("done");
    expect(FakeNotification.shown).toHaveLength(0);
  });
});
