import { describe, expect, test } from "vitest";
import type { SessionEntry } from "../api/types";
import { planTimeline, speakerKey, spanLabel, stretches } from "./timelineModel";

const agent = { kind: "agent" as const, id: "cs", name: "relaydesk 客服", color: "teal" };
const owner = { kind: "owner" as const, id: "owner", name: "个人资料" };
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

describe("what the people of a chat do not see", () => {
  const inBand = (entries: SessionEntry[], chat = true) => planTimeline(entries, chat).map((g) => g.inBand);

  test("starts with side talk and ends with what the chat sees", () => {
    const entries = [
      entry({ id: "in1", kind: "message", speaker: person, text: "hi", side_talk: false }),
      entry({ id: "o1", kind: "message", speaker: owner, text: "secret", side_talk: true }),
      entry({ id: "a1", kind: "message", speaker: agent, text: "secret reply", side_talk: true }),
      entry({ id: "out1", kind: "message", speaker: agent, text: "public reply", side_talk: false }),
    ];
    expect(inBand(entries)).toEqual([false, true, true, false]);
    expect(planTimeline(entries, true).map((g) => g.bandStart)).toEqual([false, true, false, false]);
  });

  test("goes on over tool steps and notes", () => {
    const entries = [
      entry({ id: "o1", kind: "message", speaker: owner, side_talk: true }),
      entry({ id: "t1", kind: "tool", speaker: agent, tools: [{ name: "Bash", arg: "ls", status: "completed" }] }),
      entry({ id: "n1", kind: "note", speaker: owner, text: "noted" }),
    ];
    expect(inBand(entries)).toEqual([true, true, true]);
  });

  test("includes a hand-over but never an ask", () => {
    const entries = [
      entry({ id: "h1", kind: "handoff", speaker: agent, handoff: { direction: "spawn", child_session_id: "w502" } }),
      entry({ id: "k1", kind: "ask", speaker: agent, ask_id: "a502", side_talk: true }),
    ];
    expect(inBand(entries)).toEqual([true, false]);
  });

  test("is told apart in a chat only", () => {
    const entries = [entry({ id: "o1", kind: "message", speaker: owner, side_talk: true })];
    expect(inBand(entries, false)).toEqual([false]);
  });
});

describe("stretches of work", () => {
  const at = (s: number) => `2026-12-16T14:00:${String(s).padStart(2, "0")}+08:00`;
  const say = (id: string, s: number, answer?: boolean) => entry({ id, kind: "message", speaker: agent, at: at(s), answer });
  const ask = (id: string, s: number) => entry({ id, kind: "message", speaker: owner, at: at(s) });
  const run = (id: string, s: number, over: Partial<SessionEntry> = {}) =>
    entry({ id, kind: "tool", speaker: agent, at: at(s), tools: [{ name: "Bash", arg: "ls", status: "completed" }], ...over });
  const hand = (id: string, s: number, direction: "spawn" | "child_ended" | "inbox") =>
    entry({ id, kind: "handoff", speaker: agent, at: at(s), handoff: { direction }, side_talk: true });
  const found = (entries: SessionEntry[], how = {}) => stretches(entries, how).map((f) => [f.start, f.end]);

  test("everything before the answer is one, whoever worked", () => {
    const entries = [
      ask("o1", 0),
      say("r1", 1, false),
      run("r2", 2),
      hand("h1", 5, "spawn"),
      say("r3", 6, false),
      hand("h2", 20, "child_ended"),
      entry({ id: "n1", kind: "note", speaker: agent, at: at(21), text: "测试跑完", side_talk: true }),
      entry({ id: "t1", kind: "thought", speaker: agent, at: at(22) }),
      say("r4", 40, true),
    ];
    expect(stretches(entries)).toEqual([{ start: 1, end: 8, seconds: 39, live: false }]);
  });

  test("an answer stands, also between two of them", () => {
    expect(found([ask("o1", 0), run("t1", 1), say("a1", 2, true), run("t2", 3), say("a2", 4, true)])).toEqual([
      [1, 2],
      [3, 4],
    ]);
    expect(stretches([say("a1", 1, true), say("a2", 2, true)])).toEqual([]);
  });

  test("what somebody else says, an ask and a stop stand", () => {
    const others = [
      entry({ id: "k1", kind: "ask", speaker: agent, ask_id: "a1" }),
      entry({ id: "n1", kind: "note", speaker: owner, text: "已停止" }),
      entry({ id: "p1", kind: "message", speaker: person }),
      hand("h1", 1, "inbox"),
    ];
    expect(stretches(others)).toEqual([]);
    expect(found(others.flatMap((e, i) => [run(`t${i}`, 1), e]))).toEqual([
      [0, 1],
      [2, 3],
      [4, 5],
      [6, 7],
    ]);
  });

  test("a message nobody judged was sent to somebody and stands", () => {
    expect(found([say("m1", 1), run("t1", 2), say("m2", 3)], { chat: true })).toEqual([[1, 2]]);
  });

  test("what a chat does not see is told apart there", () => {
    const entries = [hand("h1", 1, "spawn"), run("t1", 2, { side_talk: true }), say("a1", 3)];
    expect(found(entries, { chat: true })).toEqual([]);
  });

  test("it is live while an entry is, or while the session runs and it comes last", () => {
    const entries = [ask("o1", 0), run("t1", 1)];
    expect(stretches(entries, { running: true })[0]!.live).toBe(true);
    expect(stretches([...entries, say("a1", 2, true)], { running: true })[0]!.live).toBe(false);
    expect(stretches([ask("o1", 0), run("t1", 1, { live: true })])[0]!.live).toBe(true);
  });

  test("spans", () => {
    expect(spanLabel(39.2)).toBe("39 秒");
    expect(spanLabel(0.4)).toBe("");
    expect(spanLabel(130)).toBe("2 分钟");
    expect(spanLabel(3900)).toBe("1 小时 5 分钟");
  });
});
