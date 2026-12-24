import { QueryClient } from "@tanstack/react-query";
import { describe, expect, test } from "vitest";
import { MockWorld } from "../mock/world";
import { applyLiveFrame, qk, upsertEntry, type LiveTail } from "./liveCache";
import type { Ask, LiveDataFrame, Overview, Session, SessionEntry, SessionTrace, Task, Tree } from "./types";

const world = new MockWorld();
const ASK = "ask-cs-group";

function ownerMessage(id: string, seq: number, text: string): SessionEntry {
  return {
    id,
    seq,
    at: "2026-01-01T00:00:00.000Z",
    speaker: { kind: "owner", id: "owner", name: "个人资料" },
    kind: "message",
    text,
  };
}

function seeded() {
  const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const overview = world.get<Overview>("/api/overview");
  qc.setQueryData(qk.overview, overview);
  qc.setQueryData(qk.asks, { items: overview.open_asks });
  qc.setQueryData(qk.ask(ASK), overview.open_asks.find((a) => a.id === ASK));
  qc.setQueryData(qk.session("w502"), world.get("/api/sessions/w502"));
  qc.setQueryData(qk.sessions, { items: [world.get("/api/sessions/w502")] });
  qc.setQueryData(qk.entries("w502"), world.get<{ items: SessionEntry[] }>("/api/sessions/w502/entries").items);
  qc.setQueryData(qk.trace("cs-group"), world.get("/api/sessions/cs-group/trace"));
  return qc;
}

const frame = (topic: string, op: LiveDataFrame["op"], data: unknown): LiveDataFrame => ({
  topic,
  op,
  data: data as LiveDataFrame["data"],
});

describe("live cache reducer", () => {
  test("an appended entry lands in the timeline in seq order", () => {
    const qc = seeded();
    const before = qc.getQueryData<SessionEntry[]>(qk.entries("w502"))!;
    const last = before.at(-1)!;
    applyLiveFrame(qc, frame("session:w502", "append", { ...last, id: "w502#99", seq: 99 }));
    applyLiveFrame(qc, frame("session:w502", "append", { ...last, id: "w502#98", seq: 98 }));
    const ids = qc.getQueryData<SessionEntry[]>(qk.entries("w502"))!.map((e) => e.id);
    expect(ids.slice(-2)).toEqual(["w502#98", "w502#99"]);
    expect(ids).toHaveLength(before.length + 2);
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
    const s = world.get<Session>("/api/sessions/w502");
    applyLiveFrame(qc, frame("session:w502", "upsert", { ...s, status: "running" }));
    expect(qc.getQueryData<Session>(qk.session("w502"))!.status).toBe("running");
    expect(qc.getQueryData<{ items: Session[] }>(qk.sessions)!.items[0]!.status).toBe("running");
  });

  test("the sessions topic adds a session started elsewhere to the index", () => {
    const qc = seeded();
    const s = world.get<Session>("/api/sessions/w502");
    const other = { ...s, id: "n-other-tab", title: "别的标签页开的" };
    applyLiveFrame(qc, frame("sessions", "upsert", { session: other }));
    expect(qc.getQueryData<{ items: Session[] }>(qk.sessions)!.items.map((x) => x.id)).toEqual(["w502", "n-other-tab"]);
    expect(qc.getQueryData<Session>(qk.session("n-other-tab"))!.title).toBe("别的标签页开的");
    applyLiveFrame(qc, frame("sessions", "snapshot", { items: [other] }));
    expect(qc.getQueryData<{ items: Session[] }>(qk.sessions)!.items.map((x) => x.id)).toEqual(["n-other-tab"]);
  });

  test("an answered ask leaves every place that shows it open", () => {
    const qc = seeded();
    const ask = qc.getQueryData<Ask>(qk.ask(ASK))!;
    applyLiveFrame(qc, frame("asks", "upsert", { ...ask, state: "answered", answer: { kind: "option", option_index: 0 } }));
    expect(qc.getQueryData<Ask>(qk.ask(ASK))!.state).toBe("answered");
    for (const left of [qc.getQueryData<Overview>(qk.overview)!.open_asks, qc.getQueryData<{ items: Ask[] }>(qk.asks)!.items]) {
      expect(left.map((a) => a.id)).toEqual(["ask-k-quota", "ask-work-jia"]);
    }
  });

  test("an asks snapshot replaces the open list; remove drops an ask", () => {
    const qc = seeded();
    applyLiveFrame(qc, frame("asks", "snapshot", [qc.getQueryData<Ask>(qk.ask(ASK))!]));
    expect(qc.getQueryData<{ items: Ask[] }>(qk.asks)!.items.map((a) => a.id)).toEqual([ASK]);
    applyLiveFrame(qc, frame("asks", "remove", { id: ASK }));
    expect(qc.getQueryData<{ items: Ask[] }>(qk.asks)!.items).toEqual([]);
    expect(qc.getQueryData<Overview>(qk.overview)!.open_asks.some((a) => a.id === ASK)).toBe(false);
  });

  test("a finished task is followed for a week, seen or not", () => {
    const qc = seeded();
    const task = world.get<Task>("/api/tasks/k-traffic");
    qc.setQueryData(qk.following, { items: [] });
    const followed = () => qc.getQueryData<{ items: Task[] }>(qk.following)!.items.map((t) => t.id);
    applyLiveFrame(qc, frame("tasks", "upsert", task));
    expect(followed()).toEqual(["k-traffic"]);
    applyLiveFrame(qc, frame("tasks", "upsert", { ...task, seen: true }));
    expect(followed()).toEqual(["k-traffic"]);
    const longAgo = { state: "done", seen: true, done_at: new Date(Date.now() - 8 * 86_400_000).toISOString() } as const;
    applyLiveFrame(qc, frame("tasks", "upsert", { ...task, ...longAgo }));
    expect(followed()).toEqual([]);
    applyLiveFrame(qc, frame("tasks", "upsert", { ...task, ...longAgo, pinned: true }));
    expect(followed()).toEqual(["k-traffic"]);
    applyLiveFrame(qc, frame("tasks", "upsert", { ...task, pinned: true, archived: true }));
    expect(followed()).toEqual([]);
  });

  test("a live row does not cut an opened task's result short", () => {
    const qc = seeded();
    const task = world.get<Task>("/api/tasks/k-feedback");
    qc.setQueryData(qk.task(task.id), task);
    applyLiveFrame(qc, frame("tasks", "upsert", { ...task, title: "新名字", result: task.result!.slice(0, 10) }));
    expect(qc.getQueryData<Task>(qk.task(task.id))).toMatchObject({ title: "新名字", result: task.result });
  });

  test("tree and overview snapshots replace the cached document", () => {
    const qc = seeded();
    const tree = world.get<Tree>("/api/tree");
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
    // A plugin connected meanwhile brings more than its row in the list.
    const brought = [qk.plugin("news"), qk.views, qk.actions, qk.events, qk.models, qk.agentPlugins("cs")];
    for (const key of brought) qc.setQueryData(key, { items: [] });
    applyLiveFrame(qc, frame("plugins", "snapshot", null));
    for (const key of brought) expect(qc.getQueryState(key)!.isInvalidated, key.join(" ")).toBe(true);
  });

  test("a snapshot that lists only some rows leaves the others to be read again", () => {
    const qc = seeded();
    qc.setQueryData(qk.task("t-old"), { id: "t-old", state: "running" });
    qc.setQueryData(qk.ask("answered-meanwhile"), { id: "answered-meanwhile", state: "open" });
    applyLiveFrame(qc, frame("tasks", "snapshot", { items: [] }));
    applyLiveFrame(qc, frame("asks", "snapshot", []));
    expect(qc.getQueryState(qk.task("t-old"))!.isInvalidated).toBe(true);
    expect(qc.getQueryState(qk.ask("answered-meanwhile"))!.isInvalidated).toBe(true);
  });

  test("a session snapshot fills the timeline from items and keeps an untaken send", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    const s = world.get<Session>("/api/sessions/w502");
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
    const reply: SessionEntry = { ...ownerMessage("dm-main#4", 4, "我在的。"), speaker: { kind: "agent", id: "main", name: "主 Bot" } };
    applyLiveFrame(qc, frame("session:dm-main", "append", reply));
    expect(qc.getQueryData<LiveTail>(qk.tail("dm-main"))).toEqual({ said: "", thought: "" });
    expect(qc.getQueryData<SessionEntry[]>(qk.entries("dm-main"))!.at(-1)!.text).toBe("我在的。");
  });

  test("a session that stops running ends its tail; a mid-stream snapshot waits for the next reset", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    const s = { ...world.get<Session>("/api/sessions/w502"), id: "c1", kind: "conversation" as const, status: "running" as const };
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

  describe("a Worker's work moving on", () => {
    const keys = [["branchDiff", "relaydesk", "fix-502"], ["branchFiles", "relaydesk", "fix-502"], qk.preview("w502"), qk.outputs("cs-group"), ["viewData", "x", "w502"]];
    const other = ["branchDiff", "relaydesk", "quota-reset-hint"];
    function opened() {
      const qc = seeded();
      for (const key of [...keys, other]) qc.setQueryData(key, {});
      return { qc, stale: () => [...keys, other].map((key) => qc.getQueryState(key)!.isInvalidated) };
    }

    test("refetches what its branch, output and views show, and no other branch's", () => {
      const { qc, stale } = opened();
      const s = qc.getQueryData<Session>(qk.session("w502"))!;
      applyLiveFrame(qc, frame("session:w502", "upsert", { session: { ...s, title: "只改了标题" } }));
      expect(stale()).toEqual([false, false, false, false, false, false]);
      applyLiveFrame(qc, frame("session:w502", "upsert", { session: { ...s, changes: { ...s.changes, added: 99 } } }));
      expect(stale()).toEqual([true, true, true, true, true, false]);
    });

    test("a project's branches changing refetches what is shown of them, for that project", () => {
      const { qc, stale } = opened();
      const elsewhere = ["branchDiff", "docs", "main"];
      qc.setQueryData(elsewhere, {});
      applyLiveFrame(qc, frame("projects", "upsert", { id: "relaydesk" }));
      expect(stale()).toEqual([true, true, false, true, false, true]);
      expect(qc.getQueryState(elsewhere)!.isInvalidated).toBe(false);
    });

    test("a tool step moves it when it finishes, not when it starts", () => {
      const { qc, stale } = opened();
      const tool = qc.getQueryData<SessionEntry[]>(qk.entries("w502"))!.find((e) => e.kind === "tool")!;
      const step = (status: "running" | "completed") =>
        frame("session:w502", "upsert", { entry: { ...tool, tools: [...(tool.tools ?? []), { name: "Edit", arg: "a.py", status }] } });
      applyLiveFrame(qc, step("running"));
      expect(stale()).not.toContain(true);
      applyLiveFrame(qc, step("completed"));
      expect(stale()).toEqual([true, true, true, true, true, false]);
    });
  });

  test("a thing trace upsert refreshes every session trace showing that thing", () => {
    const qc = seeded();
    const t = world.get<SessionTrace>("/api/sessions/cs-group/trace");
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
