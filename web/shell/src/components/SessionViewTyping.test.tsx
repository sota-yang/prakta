import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { DraftStore } from "../app/drafts";
import type { Session, SessionEntry } from "../api/types";
import { SessionView } from "./SessionView";

const renders = vi.hoisted(() => ({ markdown: 0 }));

vi.mock("./Markdown", async (original) => ({
  ...(await original<typeof import("./Markdown")>()),
  Markdown: ({ text }: { text: string }) => {
    renders.markdown += 1;
    return <div>{text}</div>;
  },
}));

const actor = { kind: "agent" as const, id: "main", name: "助理" };
const session = {
  id: "dm-main",
  kind: "conversation",
  title: "助理",
  actor,
  place: { kind: "web" },
  status: "idle",
} as unknown as Session;
const entries: SessionEntry[] = Array.from({ length: 30 }, (_, i) => ({
  id: `dm-main#${i + 1}`,
  seq: i + 1,
  at: "2026-12-18T10:00:00Z",
  kind: "message",
  speaker: i % 2 ? actor : { kind: "owner", id: "owner", name: "你" },
  text: `第 ${i + 1} 条`,
}));
const asks = new Map();

describe("typing in a long conversation", () => {
  test("re-renders the composer, not the timeline", () => {
    const drafts = new DraftStore();
    const cb = {};
    render(<SessionView session={session} entries={entries} asksById={asks} drafts={drafts} draftKey="s:dm-main:main" cb={cb} />);
    const before = renders.markdown;
    expect(before).toBe(30);
    const box = screen.getByRole("textbox");
    for (const text of ["你", "你好", "你好啊"]) fireEvent.change(box, { target: { value: text } });
    expect((box as HTMLTextAreaElement).value).toBe("你好啊");
    expect(drafts.get("s:dm-main:main")).toBe("你好啊");
    expect(renders.markdown).toBe(before);
  });

  test("a draft set from outside shows in its composer only", () => {
    const drafts = new DraftStore();
    render(<SessionView session={session} entries={[]} asksById={asks} drafts={drafts} draftKey="s:dm-main:main" />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "x" } });
    drafts.set("s:other:main", "添加项目：");
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("x");
  });
});
