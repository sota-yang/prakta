import { act, fireEvent, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import { putSession, qk, upsertEntry } from "../api/liveCache";
import type { Ask, Session, SessionEntry } from "../api/types";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

async function write(fn: () => void) {
  await act(async () => {
    fn();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

const ask: Ask = {
  id: "ask-dm-1",
  source: "conversation",
  session_id: "dm-cs",
  thing_id: null,
  title: "",
  question: "明天下午的评审会你能来吗？",
  created_at: "2026-12-16T14:00:00+08:00",
  options: [{ label: "能来" }, { label: "来不了" }],
  allow_text: true,
  state: "open",
};

describe("an agent's question in its conversation", () => {
  test("the conversation goes on: typing sends a message, the answer names its ask", async () => {
    const r = renderApp("#/s/dm-cs");
    cleanup = r.cleanup;
    const main = () => document.querySelector<HTMLElement>('[data-pane="main"]') ?? document.body;
    await waitFor(() => expect(r.client.getQueryData<Session>(qk.session("dm-cs"))).toBeTruthy());
    const entries = () => r.client.getQueryData<SessionEntry[]>(qk.entries("dm-cs")) ?? [];
    await waitFor(() => expect(r.client.getQueryData(qk.entries("dm-cs"))).toBeTruthy());
    const seq = (entries().at(-1)?.seq ?? 0) + 1;
    const at = "2026-12-16T14:00:00+08:00";
    const agent = r.client.getQueryData<Session>(qk.session("dm-cs"))!.actor;
    const askEntry: SessionEntry = { id: `dm-cs#${seq}`, seq, at, speaker: agent, kind: "ask", ask_id: ask.id, text: ask.question };
    await write(() => {
      r.client.setQueryData(qk.ask(ask.id), ask);
      putSession(r.client, { ...r.client.getQueryData<Session>(qk.session("dm-cs"))!, status: "waiting", open_asks: [ask.id] });
      r.client.setQueryData<SessionEntry[]>(qk.entries("dm-cs"), (old) => upsertEntry(old ?? [], askEntry));
    });
    // It waits over the composer, once: the timeline does not repeat it.
    const card = await within(main()).findByRole("region", { name: "需要你决定：明天下午的评审会你能来吗？" });
    expect(within(card).getByRole("button", { name: "能来" })).toBeInTheDocument();
    expect(card.closest(".dock")).not.toBeNull();
    expect(within(main()).getAllByText(ask.question)).toHaveLength(1);

    const sent: string[] = [];
    const answered: string[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method !== "POST") return;
      if (request.url.includes("/messages")) sent.push(request.url);
      if (request.url.includes("/answer")) answered.push(request.url);
    });
    const box = within(main()).getByRole("textbox", { name: /发消息/ });
    fireEvent.change(box, { target: { value: "顺便把会议纪要发我" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(answered).toHaveLength(0);

    await write(() => {
      r.client.setQueryData(qk.ask(ask.id), { ...ask, state: "answered", answer: { kind: "option", option_index: 0 } });
      // The send refetched the timeline from the mock, which has neither entry.
      r.client.setQueryData<SessionEntry[]>(qk.entries("dm-cs"), (old) =>
        upsertEntry(upsertEntry(old ?? [], askEntry), {
          id: `dm-cs#${seq + 5}`,
          seq: seq + 5,
          at,
          speaker: { kind: "owner", id: "owner", name: "你" },
          kind: "message",
          text: "能来",
          ask_id: ask.id,
        }),
      );
    });
    expect(within(main()).queryByRole("region", { name: /需要你决定/ })).toBeNull();
    expect(main().querySelector(".asked")).toHaveTextContent("明天下午的评审会你能来吗？");
    expect(main().querySelector(".me.reply")).toHaveTextContent("能来");
  });
});
