import { afterEach, describe, expect, test, vi } from "vitest";
import { createMockWorld, type MockWorld } from "./handlers";

// The mock must send what the server sends (schemas/api.yaml `LiveFrameData`),
// or the shell's live reducer passes against the mock and fails for real.

type Frame = { topic: string; op: string; data: unknown };

const keys = (d: unknown) => (d && typeof d === "object" && !Array.isArray(d) ? Object.keys(d).sort() : []);
const isEntry = (d: unknown) => ["id", "seq", "at", "speaker", "kind"].every((k) => keys(d).includes(k));

/** The server's shape for a frame on a session topic, or why it is not one. */
function sessionShape(f: Frame): string {
  if (f.op === "append") return isEntry(f.data) ? "entry" : "bad append";
  if (f.op === "snapshot") return keys(f.data).join(",") === "items,next_cursor,session" ? "snapshot" : "bad snapshot";
  const k = keys(f.data);
  if (k.join(",") === "entry" && isEntry((f.data as { entry: unknown }).entry)) return "{entry}";
  if (k.join(",") === "session") return "{session}";
  if (k.includes("partial") && k.includes("session_id")) return "partial";
  return `bad upsert ${k.join(",")}`;
}

let world: MockWorld | undefined;
afterEach(() => {
  world?.story.stop();
  world = undefined;
  vi.useRealTimers();
});

describe("mock live frames", () => {
  test("a message, a streamed reply and an answered ask send the server's shapes", () => {
    vi.useFakeTimers();
    world = createMockWorld({ tickMs: 20 });
    const frames: Frame[] = [];
    world.db.on((topic, op, data) => frames.push({ topic, op, data }));

    world.story.message("main", "在吗");
    vi.advanceTimersByTime(5_000);
    world.story.answer("a502", { option_index: 0 });
    vi.advanceTimersByTime(5_000);

    const shapes = new Set(frames.filter((f) => f.topic.startsWith("session:")).map(sessionShape));
    expect([...shapes].filter((s) => s.startsWith("bad"))).toEqual([]);
    expect(shapes).toEqual(new Set(["entry", "{entry}", "{session}", "partial"]));
    for (const f of frames.filter((x) => x.topic === "sessions")) expect(keys(f.data)).toEqual(["session"]);

    // The reply streams as partials whose text adds up, then lands as one entry.
    const dm = frames.filter((f) => f.topic === "session:main");
    const streamed = dm
      .filter((f) => sessionShape(f) === "partial")
      .map((f) => (f.data as { partial: { text: string } }).partial.text)
      .join("");
    const reply = dm.filter((f) => f.op === "append").map((f) => f.data as { text: string; live?: boolean });
    expect(reply.at(-1)!.text).toBe(streamed);
    expect(reply.some((e) => e.live)).toBe(false);
  });

  test("snapshots match the server's per topic", () => {
    world = createMockWorld();
    expect(sessionShape({ topic: "session:w502", op: "snapshot", data: world.db.snapshotFor("session:w502") })).toBe("snapshot");
    expect(keys(world.db.snapshotFor("sessions"))).toEqual(["items"]);
    expect(world.db.snapshotFor("session:nope")).toBeNull();
  });
});
