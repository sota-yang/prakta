import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useMemo } from "react";
import { describe, expect, test } from "vitest";
import { DraftStore } from "../app/drafts";
import type { Ask, Session, SessionEntry } from "../api/types";
import { useMemorySet } from "../hooks/useMemorySet";
import { SessionView } from "./SessionView";
import { Timeline, type DisclosureState } from "./Timeline";

const agent = { kind: "agent" as const, id: "main", name: "助理" };
const owner = { kind: "owner" as const, id: "owner", name: "你" };
const session = {
  id: "dm-main",
  kind: "conversation",
  title: "助理",
  actor: agent,
  place: { kind: "web" },
  status: "idle",
} as unknown as Session;
const running = { ...session, status: "running" } as Session;

const at = (s: number) => `2026-12-21T10:00:${String(s).padStart(2, "0")}Z`;
const step = (arg: string, status: "completed" | "running" = "completed") => ({ name: "Bash", arg, status });
let seq = 0;
function entry(partial: Partial<SessionEntry> & Pick<SessionEntry, "kind" | "speaker">): SessionEntry {
  seq += 1;
  return { id: `dm-main#${seq}`, seq, at: at(0), ...partial };
}

const ask: Ask = {
  id: "a1",
  source: "conversation",
  session_id: "dm-main",
  thing_id: null,
  title: "部署",
  question: "现在部署吗？",
  created_at: at(30),
  options: [{ label: "部署" }],
  allow_text: false,
  state: "open",
};
const asks = new Map([[ask.id, ask]]);

/** A finished reply: narration, two tool cards (3 steps), a thought, the answer. */
function reply(): SessionEntry[] {
  return [
    entry({ kind: "message", speaker: owner, text: "查一下", at: at(0) }),
    entry({ kind: "message", speaker: agent, text: "我先看看日志", at: at(1) }),
    entry({ kind: "tool", speaker: agent, tools: [step("ls"), step("cat app.log")], duration: "2 秒", at: at(2) }),
    entry({ kind: "thought", speaker: agent, text: "超时在重试里", at: at(10) }),
    entry({ kind: "tool", speaker: agent, tool: step("make check"), duration: "9 秒", at: at(20) }),
    entry({ kind: "message", speaker: agent, text: "查到了：重试没退避。", at: at(40) }),
  ];
}

function Harness({ entries, s = session, commands }: { entries: SessionEntry[]; s?: Session; commands?: boolean }) {
  const opened = useMemorySet();
  const disclosure: DisclosureState = useMemo(
    () => ({ isOpen: (key) => opened.has(key), toggle: (key, open) => (open ? opened.add(key) : opened.remove(key)) }),
    [opened],
  );
  return <Timeline session={s} entries={entries} asksById={asks} disclosure={disclosure} commands={commands} />;
}

const folds = () => [...document.querySelectorAll<HTMLDetailsElement>("details.turn-fold")];

describe("turn fold", () => {
  test("a finished reply shows one line above its final message and opens to its steps in words", async () => {
    const entries = reply();
    const { rerender } = render(<Harness entries={entries} />);
    expect(folds()).toHaveLength(1);
    const fold = folds()[0]!;
    expect(fold.open).toBe(false);
    expect(fold.querySelector("summary")).toHaveTextContent("运行 3 条命令39 秒");
    expect(screen.getByText("查到了：重试没退避。")).toBeVisible();
    expect(fold).not.toContainElement(screen.getByText("查到了：重试没退避。"));
    expect(screen.queryByText("我先看看日志")).toBeNull();
    // The conversation is with this agent: its name is not repeated.
    expect(screen.queryByText("助理")).toBeNull();

    fireEvent.click(fold.querySelector("summary")!);
    expect(fold.open).toBe(true);
    expect(await screen.findByText("我先看看日志")).toBeVisible();
    expect(fold).not.toHaveTextContent("make check");

    // Remembered per run across updates.
    rerender(<Harness entries={[...entries, entry({ kind: "message", speaker: owner, text: "好" })]} />);
    expect(folds()[0]!.open).toBe(true);
  });

  test("with commands on it opens to every command and thought", async () => {
    render(<Harness entries={reply()} commands />);
    const fold = folds()[0]!;
    fireEvent.click(fold.querySelector("summary")!);
    await waitFor(() => expect(fold.querySelectorAll(".stp")).toHaveLength(3));
    expect(fold.querySelectorAll("details.thought-fold")).toHaveLength(1);
    expect(fold).toHaveTextContent("make check");
  });

  test("asks, hand-offs and owner messages stay outside folds", () => {
    const entries = [
      entry({ kind: "message", speaker: owner, text: "部署吧" }),
      entry({ kind: "tool", speaker: agent, tool: step("make build"), side_talk: false }),
      entry({ kind: "ask", speaker: agent, ask_id: "a1" }),
      entry({ kind: "message", speaker: owner, text: "部署", ask_id: "a1" }),
      entry({ kind: "tool", speaker: agent, tool: step("make deploy"), side_talk: false }),
      entry({ kind: "handoff", speaker: agent, text: "去部署", handoff: { direction: "send", to_agent_id: "ops" } }),
      entry({ kind: "message", speaker: agent, text: "交给运维了", side_talk: false }),
    ];
    render(<Harness entries={entries} />);
    expect(folds()).toHaveLength(2);
    for (const fold of folds()) {
      expect(fold.querySelector(".ask, .me, .a2a")).toBeNull();
    }
    // The open question waits above the composer, not in the timeline.
    expect(screen.queryByText("现在部署吗？")).toBeNull();
    expect(document.querySelector(".me.reply")).toHaveTextContent("部署");
    expect(screen.getByText("去部署")).toBeVisible();
    expect(screen.getByText("交给运维了")).toBeVisible();
  });

  test("a running turn shows one live line with what it is at, closed", () => {
    const entries = reply().slice(0, 4);
    entries.push(entry({ kind: "tool", speaker: agent, tool: step("make check", "running"), live: true, at: at(20) }));
    const { rerender } = render(<Harness entries={entries} s={running} />);
    const fold = folds()[0]!;
    expect(fold.open).toBe(false);
    expect(fold).toHaveAttribute("data-live", "1");
    expect(within(fold.querySelector("summary")!).getByText("正在运行命令")).toBeVisible();

    const final = entry({ kind: "message", speaker: agent, text: "查到了。", at: at(40) });
    rerender(<Harness entries={[...entries.slice(0, 4), { ...entries[4]!, live: false }, final]} s={running} />);
    expect(folds()).toHaveLength(1);
    expect(screen.getByText("查到了。")).toBeVisible();

    rerender(<Harness entries={[...entries.slice(0, 4), { ...entries[4]!, live: false }, final]} />);
    expect(folds()[0]).not.toHaveAttribute("data-live");
    expect(folds()[0]!.querySelector("summary")).toHaveTextContent("运行 3 条命令39 秒");
  });
});

describe("the live tail under a fold", () => {
  const view = (entries: SessionEntry[], tail?: { said: string; thought: string }) =>
    render(
      <SessionView
        session={running}
        entries={entries}
        asksById={asks}
        drafts={new DraftStore()}
        draftKey="s:dm-main:main"
        working
        tail={tail}
      />,
    );

  test("思考中… shows before the reply starts and gives way to the fold's live row", () => {
    const asked = [entry({ kind: "message", speaker: owner, text: "查一下" })];
    const first = view(asked);
    expect(screen.getByText("思考中…")).toBeInTheDocument();
    first.unmount();

    view([...asked, entry({ kind: "tool", speaker: agent, tool: step("ls"), side_talk: false })]);
    expect(screen.queryByText("思考中…")).toBeNull();
    expect(folds()[0]).toHaveAttribute("data-live", "1");
  });

  test("the final message streams below the fold", () => {
    view(
      [
        entry({ kind: "message", speaker: owner, text: "查一下" }),
        entry({ kind: "tool", speaker: agent, tool: step("ls"), side_talk: false }),
      ],
      { said: "查到了", thought: "" },
    );
    const bubble = document.querySelector("[data-stream]")!;
    expect(bubble).toHaveTextContent("查到了");
    expect(folds()[0]!.compareDocumentPosition(bubble) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(folds()[0]).not.toContainElement(bubble as HTMLElement);
  });
});
