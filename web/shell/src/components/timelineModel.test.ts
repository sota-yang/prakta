import { describe, expect, test } from "vitest";
import type { SessionEntry } from "../api/types";
import { planTimeline, speakerKey, stepLabel, turnFolds, workedFor } from "./timelineModel";

const agent = { kind: "agent" as const, id: "cs", name: "relaydesk 客服", color: "teal" };
const owner = { kind: "owner" as const, id: "owner", name: "你" };
const person = { kind: "person" as const, id: "p", name: "@user1" };

function entry(partial: Partial<SessionEntry> & Pick<SessionEntry, "id" | "kind" | "speaker">): SessionEntry {
  return { seq: 1, at: "2026-12-16T14:00:00+08:00", ...partial };
}

describe("speaker runs", () => {
  test("consecutive entries from the same speaker share one name line", () => {
    const entries = [
      entry({ id: "a1", kind: "message", speaker: agent, text: "one" }),
      entry({ id: "a2", kind: "message", speaker: agent, text: "two" }),
      entry({ id: "a3", kind: "message", speaker: agent, text: "three" }),
    ];
    const plan = planTimeline(entries);
    expect(plan.map((g) => g.sameSpeaker)).toEqual([false, true, true]);
    expect(speakerKey(entries[0]!)).toBe("ag:cs");
  });

  test("a person interrupts the agent run", () => {
    const entries = [
      entry({ id: "a1", kind: "message", speaker: agent }),
      entry({ id: "p1", kind: "message", speaker: person }),
      entry({ id: "a2", kind: "message", speaker: agent }),
    ];
    const plan = planTimeline(entries);
    expect(plan[1]!.sameSpeaker).toBe(false);
    expect(plan[2]!.sameSpeaker).toBe(false);
  });

  test("an agent's ask continues its run (no second name line)", () => {
    const entries = [
      entry({ id: "a1", kind: "message", speaker: agent }),
      entry({ id: "k1", kind: "ask", speaker: agent, ask_id: "a502" }),
    ];
    expect(planTimeline(entries)[1]!.sameSpeaker).toBe(true);
  });
});

describe("side-talk bands", () => {
  test("side-talk entries open a band and chat-visible entries close it", () => {
    const entries = [
      entry({ id: "in1", kind: "message", speaker: person, text: "hi", side_talk: false }),
      entry({ id: "o1", kind: "message", speaker: owner, text: "secret", side_talk: true }),
      entry({ id: "a1", kind: "message", speaker: agent, text: "secret reply", side_talk: true }),
      entry({ id: "out1", kind: "message", speaker: agent, text: "public reply", side_talk: false }),
    ];
    const plan = planTimeline(entries);
    expect(plan[0]!.bandStart).toBe(false);
    expect(plan[1]!.bandStart).toBe(true);
    expect(plan[2]!.inBand).toBe(true);
    expect(plan[3]!.bandEnd).toBe(true);
    expect(plan[3]!.inBand).toBe(false);
  });

  test("tool and note entries keep the band open", () => {
    const entries = [
      entry({ id: "o1", kind: "message", speaker: owner, side_talk: true }),
      entry({ id: "t1", kind: "tool", speaker: agent, tools: [{ name: "Bash", arg: "ls", status: "completed" }] }),
      entry({ id: "n1", kind: "note", speaker: owner, text: "noted" }),
    ];
    const plan = planTimeline(entries);
    expect(plan[1]!.bandEnd).toBe(false);
    expect(plan[2]!.inBand).toBe(true);
  });

  test("an ask closes the band even when marked side talk", () => {
    const entries = [
      entry({ id: "h1", kind: "handoff", speaker: agent, handoff: { direction: "spawn" } }),
      entry({ id: "k1", kind: "ask", speaker: agent, ask_id: "a502", side_talk: true }),
    ];
    expect(planTimeline(entries)[1]!.bandEnd).toBe(true);
  });

  test("handoffs always start a band", () => {
    const entries = [
      entry({ id: "h1", kind: "handoff", speaker: agent, handoff: { direction: "spawn", child_session_id: "w502" } }),
      entry({ id: "a1", kind: "message", speaker: agent, side_talk: false }),
    ];
    const plan = planTimeline(entries);
    expect(plan[0]!.bandStart).toBe(true);
    expect(plan[1]!.bandEnd).toBe(true);
  });
});

describe("turn folds", () => {
  const worker = { kind: "worker" as const, id: "cc", name: "Claude Code" };
  const at = (s: number) => `2026-12-16T14:00:${String(s).padStart(2, "0")}+08:00`;
  const step = (arg: string) => ({ name: "Bash", arg, status: "completed" as const });
  const reply = (speaker: SessionEntry["speaker"] = agent): SessionEntry[] => [
    entry({ id: "o1", kind: "message", speaker: owner, at: at(0) }),
    entry({ id: "r1", kind: "message", speaker, text: "先看看", at: at(1) }),
    entry({ id: "r2", kind: "tool", speaker, tools: [step("ls"), step("cat a")], at: at(2) }),
    entry({ id: "r3", kind: "thought", speaker, text: "嗯", at: at(10) }),
    entry({ id: "r4", kind: "tool", speaker, tool: step("make check"), at: at(20) }),
    entry({ id: "r5", kind: "message", speaker, text: "好了", at: at(40) }),
  ];

  test("a finished reply folds everything but its final message", () => {
    for (const speaker of [agent, worker]) {
      expect(turnFolds(reply(speaker))).toEqual([
        { start: 1, end: 5, runEnd: 6, steps: 3, seconds: 39, live: false, now: "make check" },
      ]);
    }
  });

  test("a run ending in a tool folds whole", () => {
    const entries = reply().slice(0, 5);
    expect(turnFolds(entries)).toMatchObject([{ start: 1, end: 5, runEnd: 5 }]);
  });

  test("a lone final message, or an owner or person run, stays unfolded", () => {
    expect(turnFolds([entry({ id: "a1", kind: "message", speaker: agent })])).toEqual([]);
    const said = [
      entry({ id: "p1", kind: "message", speaker: person }),
      entry({ id: "p2", kind: "message", speaker: person }),
      entry({ id: "o1", kind: "message", speaker: owner }),
      entry({ id: "o2", kind: "message", speaker: owner }),
    ];
    expect(turnFolds(said)).toEqual([]);
  });

  test("consecutive messages with no work between them stay unfolded", () => {
    const said = [
      entry({ id: "m1", kind: "message", speaker: agent, at: at(1) }),
      entry({ id: "m2", kind: "message", speaker: agent, at: at(2) }),
    ];
    expect(turnFolds(said)).toEqual([]);
  });

  test("in a chat place messages never fold; only the work between them does", () => {
    expect(turnFolds(reply(), { chat: true })).toMatchObject([{ start: 2, end: 5, runEnd: 5, steps: 3 }]);
  });

  test("asks, hand-offs, notes and other speakers end a run", () => {
    const tool = (id: string) => entry({ id, kind: "tool", speaker: agent, tool: step(id), side_talk: false });
    const entries = [
      tool("t1"),
      entry({ id: "k1", kind: "ask", speaker: agent, ask_id: "a1" }),
      tool("t2"),
      entry({ id: "n1", kind: "note", speaker: owner, text: "停了" }),
      tool("t3"),
      entry({ id: "w1", kind: "tool", speaker: worker, tool: step("w") }),
      entry({ id: "h1", kind: "handoff", speaker: agent, handoff: { direction: "send" } }),
      entry({ id: "a1", kind: "message", speaker: agent, side_talk: false }),
    ];
    expect(turnFolds(entries).map((f) => [f.start, f.end])).toEqual([
      [0, 1],
      [2, 3],
      [4, 5],
      [5, 6],
    ]);
  });

  test("entries inside a side-talk band never fold", () => {
    const entries = [
      entry({ id: "h1", kind: "handoff", speaker: agent, handoff: { direction: "spawn" } }),
      entry({ id: "t1", kind: "tool", speaker: agent, tool: step("ls") }),
      entry({ id: "t2", kind: "tool", speaker: agent, tool: step("pwd") }),
      entry({ id: "a1", kind: "message", speaker: agent, text: "回群里", side_talk: false }),
    ];
    expect(turnFolds(entries)).toEqual([]);
  });

  test("a run is live while an entry is live, or the session runs and the run ends the timeline", () => {
    const entries = reply();
    expect(turnFolds(entries, { running: true })[0]!.live).toBe(true);
    const more = [...entries, entry({ id: "o2", kind: "message", speaker: owner })];
    expect(turnFolds(more, { running: true })[0]!.live).toBe(false);
    const live = entries.slice(0, 5).map((e) => (e.id === "r4" ? { ...e, live: true } : e));
    expect(turnFolds(live)[0]!.live).toBe(true);
  });

  test("row text and step labels", () => {
    expect(workedFor({ seconds: 39.2, steps: 6 })).toBe("用时 39 秒 · 6 步");
    expect(workedFor({ seconds: 0.4, steps: 1 })).toBe("用时 不到 1 秒 · 1 步");
    expect(workedFor({ seconds: 130, steps: 0 })).toBe("用时 2 分钟");
    expect(workedFor({ seconds: 3900, steps: 2 })).toBe("用时 1 小时 5 分钟 · 2 步");
    expect(stepLabel({ name: "Edit", arg: "src/a.ts +12 −3", status: "completed" })).toBe("Edit src/a.ts");
    expect(stepLabel({ name: "Bash", arg: "make check", status: "running" })).toBe("make check");
  });
});
