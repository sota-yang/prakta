import { act, fireEvent, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { applyLiveFrame, putSession, qk } from "../api/liveCache";
import type { LiveDataFrame, Session, SessionEntry } from "../api/types";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

const frame = (topic: string, op: LiveDataFrame["op"], data: unknown): LiveDataFrame => ({
  topic,
  op,
  data: data as LiveDataFrame["data"],
});

/** Writes to the query cache, then lets react-query's batched notify (a timer) render. */
async function write(fn: () => void) {
  await act(async () => {
    fn();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function openDm() {
  const r = renderApp("#/s/dm-cs");
  cleanup = r.cleanup;
  const main = () => document.querySelector<HTMLElement>('[data-pane="main"]') ?? document.body;
  await waitFor(() => expect(main().querySelector(".convtop")).not.toBeNull());
  await waitFor(() => expect(r.client.getQueryData<Session>(qk.session("dm-cs"))).toBeTruthy());
  const running = () => write(() => putSession(r.client, { ...r.client.getQueryData<Session>(qk.session("dm-cs"))!, status: "running" }));
  return { r, main, running };
}

describe("a conversation streaming in", () => {
  test("在想… while it works; partials stream into a tail the final entry replaces", async () => {
    const { r, main, running } = await openDm();
    expect(within(main()).queryByText("思考中…")).toBeNull();
    await running();
    expect(within(main()).getByText("思考中…")).toBeInTheDocument();

    const part = (type: "said" | "thought", text: string, reset = false) =>
      write(() => applyLiveFrame(r.client, frame("session:dm-cs", "upsert", { session_id: "dm-cs", partial: { type, text, partial: true }, reset })));
    await part("thought", "先查一下额度", true);
    // Reasoning is not drawn: the working row stays until the reply streams.
    expect(within(main()).queryByText("先查一下额度")).toBeNull();
    expect(within(main()).getByText("思考中…")).toBeInTheDocument();
    await part("said", "额度");
    await part("said", "还剩 12 次。");
    const bubble = main().querySelector("[data-stream]")!;
    expect(bubble).toHaveTextContent("额度还剩 12 次。");
    expect(within(main()).queryByText("思考中…")).toBeNull();

    const entries = r.client.getQueryData<SessionEntry[]>(qk.entries("dm-cs")) ?? [];
    const seq = (entries.at(-1)?.seq ?? 0) + 1;
    const reply: SessionEntry = {
      id: `dm-cs#${seq}`,
      seq,
      at: "2026-12-16T14:40:00+08:00",
      speaker: { kind: "agent", id: "cs", name: "relaydesk 客服", color: "teal", icon: "headset" },
      kind: "message",
      text: "额度还剩 12 次。",
    };
    await write(() => applyLiveFrame(r.client, frame("session:dm-cs", "append", reply)));
    expect(main().querySelector("[data-stream]")).toBeNull();
    expect(within(main()).getAllByText("额度还剩 12 次。")).toHaveLength(1);
  });

  test("a streaming reply renders Markdown while it is still arriving", async () => {
    const { r, main } = await openDm();
    const part = (type: "said" | "thought", text: string, reset = false) =>
      write(() => applyLiveFrame(r.client, frame("session:dm-cs", "upsert", { session_id: "dm-cs", partial: { type, text, partial: true }, reset })));
    await part("said", "## 结论\n\n**还剩** 12 次", true);
    const bubble = main().querySelector("[data-stream]")!;
    expect(bubble.querySelector("h2")?.textContent).toBe("结论");
    expect(bubble.querySelector("strong")?.textContent).toBe("还剩");
    expect(bubble.textContent).not.toContain("**");
  });

  test("停下 stops an agent's running turn", async () => {
    const { r, main, running } = await openDm();
    expect(within(main()).queryByRole("button", { name: /停止/ })).toBeNull();
    await running();
    let stopped = "";
    r.server.use(
      http.post("*/api/sessions/:id/stop", ({ params }) => {
        stopped = String(params.id);
        return HttpResponse.json({ ...r.client.getQueryData<Session>(qk.session("dm-cs"))!, status: "idle" });
      }),
    );
    fireEvent.click(within(main()).getByRole("button", { name: /停止/ }));
    await waitFor(() => expect(stopped).toBe("dm-cs"));
    await waitFor(() => expect(within(main()).queryByRole("button", { name: /停止/ })).toBeNull());
    expect(within(main()).queryByText("思考中…")).toBeNull();
  });
});
