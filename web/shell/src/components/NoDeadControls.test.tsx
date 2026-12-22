import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import type { Session, SessionEntry } from "../api/types";
import { example } from "../mock/examples";
import { ChangeCard } from "./AgentFiles";
import { ListRow } from "./Overview";
import { A2aRow } from "./Timeline";

// A control that cannot act is not drawn as one: no button that does nothing.

const session = example<Session>("getSession", "cs-group")!;
const told = example<{ items: SessionEntry[] }>("listSessionEntries", "cs-group")!.items.find(
  (e) => e.handoff?.direction === "send",
)!;

describe("controls without a destination", () => {
  test("a message to an agent with no conversation yet has no chip to open it", () => {
    const onSplit = vi.fn();
    const { container, rerender } = render(<A2aRow entry={told} session={session} cb={{ onSplit }} />);
    fireEvent.click(container.querySelector(".chip")!);
    expect(onSplit).toHaveBeenCalledWith("main");

    const unknown = { ...told, handoff: { ...told.handoff, to_session_id: null } };
    rerender(<A2aRow entry={unknown} session={session} cb={{ onSplit }} />);
    expect(container.querySelector(".chip")).toBeNull();
    expect(container.textContent).toContain("发给");
  });

  test("a done row without a conversation is not a button", () => {
    const { container, rerender } = render(<ListRow state="done" done title="修 502" onClick={() => {}} />);
    expect(container.querySelector("button.lrow")).not.toBeNull();
    rerender(<ListRow state="done" done title="修 502" />);
    expect(container.querySelector("button")).toBeNull();
    expect(container.querySelector(".lrow")).toHaveTextContent("修 502");
  });

  test("a reviewer change shows 撤销 and 查看过程 only when they can act", () => {
    const { rerender } = render(<ChangeCard title="评审改了" line="不要在周末退款" />);
    expect(screen.queryByRole("button", { name: "撤销" })).toBeNull();
    expect(screen.queryByRole("button", { name: "查看过程" })).toBeNull();
    rerender(<ChangeCard title="评审改了" line="不要在周末退款" onRevert={() => {}} onTrace={() => {}} />);
    expect(screen.getByRole("button", { name: "撤销" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "查看过程" })).toBeInTheDocument();
  });
});
