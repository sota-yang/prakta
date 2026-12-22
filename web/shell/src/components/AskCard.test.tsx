import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import type { Ask } from "../api/types";
import { AskCard, questionLine } from "./AskCard";
import { AskItem } from "./Overview";

const ask: Ask = {
  id: "a1",
  source: "conversation",
  session_id: "cs-group",
  thing_id: "t502",
  title: "修 502",
  question: "合并 PR #41 并部署？",
  created_at: "2026-12-16T14:22:00+08:00",
  options: [{ label: "合并并部署" }, { label: "先不合，留着" }],
  facts: [{ label: "问题", text: "超时后立刻重试" }],
  allow_text: true,
  state: "open",
};

describe("AskCard", () => {
  test("renders question, facts and options; first option is primary", () => {
    render(<AskCard ask={ask} />);
    expect(screen.getByText("合并 PR #41 并部署？")).toBeInTheDocument();
    expect(screen.getByText("超时后立刻重试")).toBeInTheDocument();
    const buttons = screen.getAllByRole("button");
    expect(buttons[0]).toHaveClass("pri");
    expect(screen.getByRole("button", { name: "合并并部署" })).toBeInTheDocument();
  });

  test("clicking an option reports its index", () => {
    const onAnswer = vi.fn();
    render(<AskCard ask={ask} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "先不合，留着" }));
    expect(onAnswer).toHaveBeenCalledWith("a1", 1);
  });

  test("free-text input answers with index -1 on Enter", () => {
    const onAnswer = vi.fn();
    render(<AskCard ask={ask} onAnswer={onAnswer} />);
    const input = screen.getByPlaceholderText("其他回答…");
    fireEvent.change(input, { target: { value: "稍后再说" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onAnswer).toHaveBeenCalledWith("a1", -1, "稍后再说");
  });

  test("IME composition Enter does not submit", () => {
    const onAnswer = vi.fn();
    render(<AskCard ask={ask} onAnswer={onAnswer} />);
    const input = screen.getByPlaceholderText("其他回答…");
    fireEvent.change(input, { target: { value: "中文" } });
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(onAnswer).not.toHaveBeenCalled();
  });

  test("key hints only render when keys enabled (focused overview item)", () => {
    const { rerender } = render(<AskCard ask={ask} keys={false} />);
    expect(screen.queryByText("1")).not.toBeInTheDocument();
    rerender(<AskCard ask={ask} keys />);
    expect(screen.getByText("1")).toBeInTheDocument();
  });

  test("answered ask renders the dashed one-liner", () => {
    const done: Ask = { ...ask, state: "answered", answer: { kind: "option", option_index: 0 } };
    render(<AskCard ask={done} />);
    expect(screen.getByText("合并并部署")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "合并并部署" })).not.toBeInTheDocument();
  });

  test("an extra action shows only when it leads somewhere", () => {
    const onExtra = vi.fn();
    const extras: Ask["extra_actions"] = [
      { label: "看改动", open_pane: { tab: "diff", session_id: "w502" } },
      { label: "看 SOUL", open_doc: { agent_id: "cs", file_id: "agent" } },
      { label: "哪也不去" },
    ];
    render(<AskCard ask={{ ...ask, extra_actions: extras }} onExtra={onExtra} />);
    expect(screen.queryByRole("button", { name: "哪也不去" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "看 SOUL" }));
    expect(onExtra).toHaveBeenCalledWith(expect.objectContaining({ id: "a1" }), 1);
    expect(screen.getByRole("button", { name: "看改动" })).toBeInTheDocument();
  });

  test("mini mode offers 去那个对话", () => {
    const onOpen = vi.fn();
    render(<AskCard ask={ask} mode="mini" onOpenSession={onOpen} />);
    fireEvent.click(screen.getByRole("button", { name: "去那个对话" }));
    expect(onOpen).toHaveBeenCalledWith("cs-group");
  });

  test("the question renders as Markdown", () => {
    const md: Ask = { ...ask, question: "合并 **PR #41** 并部署？\n\n- 改：重试退避\n- 影响：relay 断 20 秒" };
    const { container } = render(<AskCard ask={md} />);
    expect(screen.getByText("PR #41").tagName).toBe("STRONG");
    expect(container.querySelectorAll(".q li")).toHaveLength(2);
    expect(container.textContent).not.toContain("**");
  });

  test("an option shows pending until the answer settles; the others wait", async () => {
    let settle: () => void = () => {};
    const onAnswer = vi.fn(() => new Promise<void>((r) => (settle = r)));
    render(<AskCard ask={ask} onAnswer={onAnswer} />);
    const merge = screen.getByRole("button", { name: "合并并部署" });
    fireEvent.click(merge);
    expect(merge).toHaveAttribute("aria-busy", "true");
    expect(merge).toBeDisabled();
    expect(screen.getByRole("button", { name: "先不合，留着" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "先不合，留着" }));
    expect(onAnswer).toHaveBeenCalledTimes(1);
    await act(async () => settle());
    expect(merge).not.toBeDisabled();
    expect(merge).not.toHaveAttribute("aria-busy");
  });

  test("typed text stays in the input when the answer fails, and clears once it succeeds", async () => {
    let fail = true;
    const onAnswer = vi.fn(() => (fail ? Promise.reject(new Error("500")) : Promise.resolve()));
    render(<AskCard ask={ask} onAnswer={onAnswer} />);
    const input = screen.getByPlaceholderText("其他回答…") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "先等等" } });
    await act(async () => {
      fireEvent.keyDown(input, { key: "Enter" });
    });
    expect(onAnswer).toHaveBeenCalledWith("a1", -1, "先等等");
    expect(input.value).toBe("先等等");
    fail = false;
    await act(async () => {
      fireEvent.keyDown(input, { key: "Enter" });
    });
    expect(input.value).toBe("");
  });

  test("an answered ask's line shows the question's first line without marks", () => {
    expect(questionLine("## 合并 **PR #41**？\n\n影响……")).toBe("合并 PR #41？");
  });

  test("the overview item without a title names the question once", () => {
    const untitled: Ask = { ...ask, title: "", question: "用哪个端口？" };
    const { container } = render(<AskItem ask={untitled} index={0} />);
    expect(container.querySelector(".ttl")?.textContent).toBe("用哪个端口？");
    expect(container.querySelector(".q2")).toBeNull();
  });
});
