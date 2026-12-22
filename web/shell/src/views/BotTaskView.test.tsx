import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;
const pane = () => document.getElementById("rp")!;

/** Bodies of the conversations the view starts. */
function recordStarts(r: ReturnType<typeof renderApp>) {
  const posted: Array<Record<string, unknown>> = [];
  r.server.events.on("request:start", ({ request }) => {
    if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
      void request
        .clone()
        .json()
        .then((b) => posted.push(b as Record<string, unknown>));
    }
  });
  return posted;
}

async function boot(hash: string) {
  const r = renderApp(hash, { width: 1440 });
  cleanup = r.cleanup;
  await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
  return r;
}

function send(text: string) {
  const box = within(main()).getByRole("textbox");
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: "Enter" });
}

describe("新建 Bot", () => {
  test("the sidebar + opens it; sending starts a fresh 我的助理 conversation", async () => {
    const r = renderApp("#/", { width: 1440 });
    cleanup = r.cleanup;
    fireEvent.click(await screen.findByRole("button", { name: "新建 Bot" }));
    await within(main()).findByRole("heading", { name: "新建 Bot" });
    expect(window.location.hash).toBe("#/newbot");
    await waitFor(() => expect(main().querySelector(".pick.static")).toHaveTextContent("我的助理"));
    const posted = recordStarts(r);
    send("每天早上汇总群里的未读消息发给我");
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/s\/n/));
    expect(posted).toEqual([
      expect.objectContaining({
        kind: "conversation",
        agent_id: "main",
        task: true,
        prompt: "新建 Bot：每天早上汇总群里的未读消息发给我",
      }),
    ]);
    expect(screen.queryByRole("heading", { name: "新建 Bot" })).toBeNull();
  });
  test("a failed start keeps the text and says so", async () => {
    const r = await boot("#/newbot");
    await within(main()).findByRole("heading", { name: "新建 Bot" });
    r.server.use(http.post("*/api/sessions", () => HttpResponse.json({ error: { code: "x", message: "x" } }, { status: 500 })));
    send("每周五汇总");
    expect(await screen.findByText("创建对话失败，草稿已保留")).toBeInTheDocument();
    expect(within(main()).getByRole("textbox")).toHaveValue("每周五汇总");
    expect(window.location.hash).toBe("#/newbot");
  });
});

describe("编辑 Bot", () => {
  test("names the Bot in the first message and shows its files beside the conversation", async () => {
    const r = await boot("#/editbot/cs");
    await within(main()).findByRole("heading", { name: "编辑「relaydesk 客服」" });
    const posted = recordStarts(r);
    send("回复更简短");
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/s\/n[^?]*\?pane=afiles&agent=cs$/));
    expect(posted[0]).toEqual(
      expect.objectContaining({ agent_id: "main", prompt: "编辑 Bot「relaydesk 客服」（cs）：回复更简短" }),
    );
    expect(await within(pane()).findByText("SOUL.md")).toBeInTheDocument();
    expect(within(pane()).getByText("relaydesk 客服")).toBeInTheDocument();
  });

  test("an unknown Bot says so instead of starting anything", async () => {
    await boot("#/editbot/nobody");
    expect(await within(main()).findByText("找不到这个 Bot")).toBeInTheDocument();
  });
});

describe("定时任务", () => {
  test("新建定时任务 names the Bot in the first message", async () => {
    const r = await boot("#/newsched/cs");
    await within(main()).findByRole("heading", { name: "新建定时任务 · relaydesk 客服" });
    const posted = recordStarts(r);
    send("每个工作日 9 点汇总昨天的群消息");
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/s\/n/));
    expect(posted[0]).toEqual(
      expect.objectContaining({
        agent_id: "main",
        prompt: "新建定时任务（Bot「relaydesk 客服」，cs）：每个工作日 9 点汇总昨天的群消息",
      }),
    );
  });

  test("编辑定时任务 names the schedule; an unknown one says so", async () => {
    const r = await boot("#/editsched/sch-weekly-review");
    const heading = await within(main()).findByRole("heading", { name: /^编辑定时任务「.+」$/ });
    const title = /「(.+)」/.exec(heading.textContent ?? "")![1]!;
    const posted = recordStarts(r);
    send("改到每周一 10 点");
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/s\/n/));
    expect(posted[0]).toEqual(
      expect.objectContaining({ prompt: `编辑定时任务「${title}」（sch-weekly-review）：改到每周一 10 点` }),
    );
    cleanup?.();
    await boot("#/editsched/sch-nope");
    expect(await within(main()).findByText("找不到这个定时任务")).toBeInTheDocument();
  });
});

