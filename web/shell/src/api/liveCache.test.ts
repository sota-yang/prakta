import { QueryClient } from "@tanstack/react-query";
import { describe, expect, test } from "vitest";
import { example, liveExample } from "../mock/examples";
import { applyLiveFrame, qk, upsertEntry, type LiveTail } from "./liveCache";
import type { AgentThings, Ask, LiveDataFrame, Overview, Session, SessionEntry, SessionTrace, Tree } from "./types";

function ownerMessage(id: string, seq: number, text: string): SessionEntry {
  return {
    id,
    seq,
    at: "2026-01-01T00:00:00.000Z",
    speaker: { kind: "owner", id: "owner", name: "你" },
    kind: "message",
    text,
  };
}

function seeded() {
  const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const overview = example<Overview>("getOverview")!;
  qc.setQueryData(qk.overview, overview);
  qc.setQueryData(qk.asks, { items: overview.open_asks });
  qc.setQueryData(qk.ask("a502"), example<Ask>("getAsk", "a502"));
  qc.setQueryData(qk.agentThings("cs"), example<AgentThings>("getAgentThings", "cs"));
  qc.setQueryData(qk.session("w502"), example<Session>("getSession", "w502"));
  qc.setQueryData(qk.sessions, { items: [example<Session>("getSession", "w502")] });
  qc.setQueryData(qk.entries("w502"), example<{ items: SessionEntry[] }>("listSessionEntries", "w502")!.items);
  qc.setQueryData(qk.trace("cs-group"), example<SessionTrace>("getSessionTrace"));
  return qc;
}

const frame = (topic: string, op: LiveDataFrame["op"], data: unknown): LiveDataFrame => ({
  topic,
  op,
  data: data as LiveDataFrame["data"],
});

describe("live cache reducer", () => {
  test("the example append frame lands in the session's timeline in seq order", () => {
    const qc = seeded();
    const f = liveExample<LiveDataFrame>("LiveServerDataAppend")!;
    const e = { ...(f.data as SessionEntry), id: "w502#8", seq: 8 };
    applyLiveFrame(qc, { ...f, data: e });
    const list = qc.getQueryData<SessionEntry[]>(qk.entries("w502"))!;
    expect(list[list.length - 1]!.id).toBe("w502#8");
    expect(list.map((x) => x.seq)).toEqual([...list.map((x) => x.seq)].sort((a, b) => a - b));
  });

  test("an upsert of an existing entry replaces it (live tool card growing)", () => {
    const qc = seeded();
    const before = qc.getQueryData<SessionEntry[]>(qk.entries("w502"))!;
    const tool = before.find((e) => e.kind === "tool")!;
    applyLiveFrame(qc, frame("session:w502", "upsert", { ...tool, tools: [...(tool.tools ?? []), { name: "Bash", arg: "ls", status: "running" }] }));
    const after = qc.getQueryData<SessionEntry[]>(qk.entries("w502"))!;
    expect(after.length).toBe(before.length);
    expect(after.find((e) => e.id === tool.id)!.tools!.at(-1)!.arg).toBe("ls");
  });

  test("a session upsert updates the session and the sessions index", () => {
    const qc = seeded();
    const s = example<Session>("getSession", "w502")!;
    applyLiveFrame(qc, frame("session:w502", "upsert", { ...s, status: "running" }));
    expect(qc.getQueryData<Session>(qk.session("w502"))!.status).toBe("running");
    expect(qc.getQueryData<{ items: Session[] }>(qk.sessions)!.items[0]!.status).toBe("running");
  });

  test("the sessions topic adds a session started elsewhere to the index", () => {
    const qc = seeded();
    const s = example<Session>("getSession", "w502")!;
    const other = { ...s, id: "n-other-tab", title: "别的标签页开的" };
    applyLiveFrame(qc, frame("sessions", "upsert", { session: other }));
    expect(qc.getQueryData<{ items: Session[] }>(qk.sessions)!.items.map((x) => x.id)).toEqual(["w502", "n-other-tab"]);
    expect(qc.getQueryData<Session>(qk.session("n-other-tab"))!.title).toBe("别的标签页开的");
    applyLiveFrame(qc, frame("sessions", "snapshot", { items: [other] }));
    expect(qc.getQueryData<{ items: Session[] }>(qk.sessions)!.items.map((x) => x.id)).toEqual(["n-other-tab"]);
  });

  test("an answered ask is written into every resource that shows it", () => {
    const qc = seeded();
    const ask = example<Ask>("getAsk", "a502")!;
    applyLiveFrame(qc, frame("asks", "upsert", { ...ask, state: "answered", answer: { kind: "option", option_index: 0 } }));
    expect(qc.getQueryData<Ask>(qk.ask("a502"))!.state).toBe("answered");
    const ov = qc.getQueryData<Overview>(qk.overview)!;
    expect(ov.open_asks.map((a) => a.id)).toEqual(["ajia"]);
    expect(ov.figures.find((f) => f.key === "wait")!.value).toBe(1);
    expect(qc.getQueryData<{ items: Ask[] }>(qk.asks)!.items.map((a) => a.id)).toEqual(["ajia"]);
    expect(qc.getQueryData<AgentThings>(qk.agentThings("cs"))!.asks).toEqual([]);
  });

  test("the example asks snapshot replaces the open list; remove drops an ask", () => {
    const qc = seeded();
    applyLiveFrame(qc, liveExample<LiveDataFrame>("LiveServerDataSnapshot")!);
    expect(qc.getQueryData<{ items: Ask[] }>(qk.asks)!.items.map((a) => a.id)).toEqual(["a502"]);
    applyLiveFrame(qc, frame("asks", "remove", { id: "a502" }));
    expect(qc.getQueryData<{ items: Ask[] }>(qk.asks)!.items).toEqual([]);
    expect(qc.getQueryData<Overview>(qk.overview)!.open_asks.some((a) => a.id === "a502")).toBe(false);
  });

  test("tree and overview snapshots replace the cached document", () => {
    const qc = seeded();
    const tree = example<Tree>("getTree")!;
    applyLiveFrame(qc, frame("tree", "snapshot", { ...tree, open_ask_count: 0 }));
    expect(qc.getQueryData<Tree>(qk.tree)!.open_ask_count).toBe(0);
  });

  test("a snapshot with null data marks the topic's queries stale for refetch", () => {
    const qc = seeded();
    applyLiveFrame(qc, frame("session:w502", "snapshot", null));
    expect(qc.getQueryState(qk.entries("w502"))!.isInvalidated).toBe(true);
    expect(qc.getQueryState(qk.session("w502"))!.isInvalidated).toBe(true);
    applyLiveFrame(qc, frame("asks", "snapshot", null));
    expect(qc.getQueryState(qk.overview)!.isInvalidated).toBe(true);
  });

  test("a session snapshot fills the timeline from items and keeps an untaken send", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    const s = example<Session>("getSession", "w502")!;
    qc.setQueryData<SessionEntry[]>(qk.entries("w502"), [ownerMessage("w502#1", 1, "旧的"), ownerMessage("w502#sent-3", 3, "刚发")]);
    applyLiveFrame(
      qc,
      frame("session:w502", "snapshot", {
        session: s,
        items: [ownerMessage("w502#1", 1, "旧的"), ownerMessage("w502#2", 2, "断线时到的")],
        next_cursor: null,
      }),
    );
    const list = qc.getQueryData<SessionEntry[]>(qk.entries("w502"))!;
    expect(list.map((e) => e.id)).toEqual(["w502#1", "w502#2", "w502#sent-3"]);
    expect(qc.getQueryData<Session>(qk.session("w502"))!.id).toBe("w502");
  });

  test("partials grow the live tail; the appended reply ends it", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    const part = (type: "said" | "thought", text: string, reset?: boolean) =>
      frame("session:dm-main", "upsert", { session_id: "dm-main", partial: { type, text, partial: true }, ...(reset ? { reset } : {}) });
    applyLiveFrame(qc, part("thought", "想想", true));
    applyLiveFrame(qc, part("said", "在"));
    applyLiveFrame(qc, part("said", "的。"));
    expect(qc.getQueryData<LiveTail>(qk.tail("dm-main"))).toEqual({ said: "在的。", thought: "想想" });
    // A retry starts the stream over.
    applyLiveFrame(qc, part("said", "我在", true));
    expect(qc.getQueryData<LiveTail>(qk.tail("dm-main"))).toEqual({ said: "我在", thought: "" });
    // The owner's own message does not end it; the agent's reply does.
    applyLiveFrame(qc, frame("session:dm-main", "append", ownerMessage("dm-main#3", 3, "插一句")));
    expect(qc.getQueryData<LiveTail>(qk.tail("dm-main"))!.said).toBe("我在");
    const reply: SessionEntry = { ...ownerMessage("dm-main#4", 4, "我在的。"), speaker: { kind: "agent", id: "main", name: "助理" } };
    applyLiveFrame(qc, frame("session:dm-main", "append", reply));
    expect(qc.getQueryData<LiveTail>(qk.tail("dm-main"))).toEqual({ said: "", thought: "" });
    expect(qc.getQueryData<SessionEntry[]>(qk.entries("dm-main"))!.at(-1)!.text).toBe("我在的。");
  });

  test("a session that stops running ends its tail; a mid-stream snapshot waits for the next reset", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    const s = { ...example<Session>("getSession", "w502")!, id: "c1", kind: "conversation" as const, status: "running" as const };
    const part = (text: string, reset?: boolean) =>
      frame("session:c1", "upsert", { session_id: "c1", partial: { type: "said", text, partial: true }, ...(reset ? { reset } : {}) });
    applyLiveFrame(qc, part("半句", true));
    applyLiveFrame(qc, frame("session:c1", "upsert", { session: { ...s, status: "idle" } }));
    expect(qc.getQueryData<LiveTail>(qk.tail("c1"))!.said).toBe("");

    applyLiveFrame(qc, frame("session:c1", "snapshot", { session: s, items: [], next_cursor: null }));
    applyLiveFrame(qc, part("后半句"));
    expect(qc.getQueryData<LiveTail>(qk.tail("c1"))!.said).toBe("");
    applyLiveFrame(qc, part("新的一句", true));
    expect(qc.getQueryData<LiveTail>(qk.tail("c1"))).toEqual({ said: "新的一句", thought: "" });
  });

  test("a session whose work moves on refetches its branch views and agent things", () => {
    const qc = seeded();
    const keys = [qk.diff("w502"), qk.panel("w502", "files"), qk.file("w502", "a.py"), qk.agentThings("cs")];
    for (const k of keys.slice(0, 3)) qc.setQueryData(k, {});
    const stale = () => keys.map((k) => qc.getQueryState(k)!.isInvalidated);
    const s = qc.getQueryData<Session>(qk.session("w502"))!;
    applyLiveFrame(qc, frame("session:w502", "upsert", { session: { ...s, title: "只改了标题" } }));
    expect(stale()).toEqual([false, false, false, false]);
    applyLiveFrame(qc, frame("session:w502", "upsert", { session: { ...s, changes: { ...s.changes, added: "+99" } } }));
    expect(stale()).toEqual([true, true, true, true]);
  });

  test("a tool step finishing refetches the diff; an overview count moving refetches cards", () => {
    const qc = seeded();
    qc.setQueryData(qk.diff("w502"), {});
    qc.setQueryData(qk.cards, { items: [] });
    const tool = qc.getQueryData<SessionEntry[]>(qk.entries("w502"))!.find((e) => e.kind === "tool")!;
    applyLiveFrame(qc, frame("session:w502", "upsert", { entry: { ...tool, tools: [...(tool.tools ?? []), { name: "Edit", arg: "a.py", status: "running" }] } }));
    expect(qc.getQueryState(qk.diff("w502"))!.isInvalidated).toBe(false);
    applyLiveFrame(qc, frame("session:w502", "upsert", { entry: { ...tool, tools: [...(tool.tools ?? []), { name: "Edit", arg: "a.py", status: "completed" }] } }));
    expect(qc.getQueryState(qk.diff("w502"))!.isInvalidated).toBe(true);

    const ov = qc.getQueryData<Overview>(qk.overview)!;
    applyLiveFrame(qc, frame("overview", "upsert", { ...ov }));
    expect(qc.getQueryState(qk.cards)!.isInvalidated).toBe(false);
    applyLiveFrame(qc, frame("overview", "upsert", { ...ov, done_today: [] }));
    expect(qc.getQueryState(qk.cards)!.isInvalidated).toBe(true);
  });

  test("a thing trace upsert refreshes every session trace showing that thing", () => {
    const qc = seeded();
    const t = example<SessionTrace>("getSessionTrace")!;
    applyLiveFrame(qc, frame(`thing:${t.thing.id}`, "upsert", { ...t.trace, steps: t.trace.steps.slice(0, 2) }));
    expect(qc.getQueryData<SessionTrace>(qk.trace("cs-group"))!.trace.steps.length).toBe(2);
  });

  test("the real owner entry consumes the provisional #sent bubble (no duplicate)", () => {
    const provisional = ownerMessage("dm-main#sent-3", 3, "我发的信息怎么重复");
    const real = ownerMessage("dm-main#3", 3, "我发的信息怎么重复");
    const after = upsertEntry([provisional], real);
    expect(after).toHaveLength(1);
    expect(after[0]!.id).toBe("dm-main#3");
  });

  test("a live append frame reconciles the provisional bubble through the cache", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    qc.setQueryData<SessionEntry[]>(qk.entries("dm-main"), [
      ownerMessage("dm-main#sent-1", 1, "先问一句"),
      ownerMessage("dm-main#sent-2", 2, "我发的信息怎么重复"),
    ]);
    applyLiveFrame(qc, frame("session:dm-main", "append", ownerMessage("dm-main#2", 2, "我发的信息怎么重复")));
    const list = qc.getQueryData<SessionEntry[]>(qk.entries("dm-main"))!;
    expect(list).toHaveLength(2);
    expect(list.map((e) => e.id)).toEqual(["dm-main#sent-1", "dm-main#2"]);
  });

  test("a wrapped {entry} upsert frame is unwrapped and reconciles", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    qc.setQueryData<SessionEntry[]>(qk.entries("dm-main"), [ownerMessage("dm-main#sent-1", 1, "同文")]);
    applyLiveFrame(qc, frame("session:dm-main", "upsert", { entry: ownerMessage("dm-main#1", 1, "同文") }));
    const list = qc.getQueryData<SessionEntry[]>(qk.entries("dm-main"))!;
    expect(list).toHaveLength(1);
    expect(list[0]!.id).toBe("dm-main#1");
  });

  test("two identical messages pair FIFO with their two provisionals", () => {
    const first = ownerMessage("s#sent-1", 1, "同一句");
    const second = ownerMessage("s#sent-2", 2, "同一句");
    let list = upsertEntry([first, second], ownerMessage("s#1", 1, "同一句"));
    expect(list.map((e) => e.id)).toEqual(["s#1", "s#sent-2"]);
    list = upsertEntry(list, ownerMessage("s#2", 2, "同一句"));
    expect(list.map((e) => e.id)).toEqual(["s#1", "s#2"]);
  });

  test("a mismatched text or far-away seq does not consume the provisional", () => {
    const provisional = ownerMessage("s#sent-1", 1, "原文");
    const otherText = ownerMessage("s#2", 2, "另一条");
    const afterText = upsertEntry([provisional], otherText);
    expect(afterText).toHaveLength(2);
    expect(afterText.map((e) => e.id)).toContain("s#sent-1");

    const far = ownerMessage("s#9", 9, "原文");
    const afterFar = upsertEntry([provisional], far);
    expect(afterFar).toHaveLength(2);
    expect(afterFar.map((e) => e.id)).toContain("s#sent-1");
  });

  test("a late provisional is dropped when the real entry already arrived", () => {
    const real = ownerMessage("dm-main#3", 3, "我发的信息怎么重复");
    const lateProvisional = ownerMessage("dm-main#sent-3", 3, "我发的信息怎么重复");
    const after = upsertEntry([real], lateProvisional);
    expect(after).toHaveLength(1);
    expect(after[0]!.id).toBe("dm-main#3");
  });
});
