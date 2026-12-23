import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import type { Ask } from "../api/types";
import { AskCard, questionLine } from "./AskCard";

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

  test("with a composer under it that answers, it has no field of its own and says so", () => {
    render(<AskCard ask={ask} typeBelow waiting={2} />);
    expect(screen.queryByPlaceholderText("其他回答…")).toBeNull();
    expect(screen.getByText("也可以在下面直接说，后面还有 2 个问题")).toBeInTheDocument();
  });

  test("a card names who asks and leads to the conversation", () => {
    const onOpen = vi.fn();
    render(<AskCard ask={ask} mode="card" from="relaydesk 客服" onOpenSession={onOpen} />);
    expect(screen.getByText("relaydesk 客服")).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("其他回答…")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "看详情" }));
    expect(onOpen).toHaveBeenCalledWith("cs-group");
  });

  test("a card takes words only when there is nothing to pick", () => {
    const onAnswer = vi.fn();
    const { rerender } = render(<AskCard ask={ask} mode="card" onAnswer={onAnswer} />);
    expect(screen.queryByRole("textbox")).toBeNull();
    rerender(<AskCard ask={{ ...ask, options: [] }} mode="card" onAnswer={onAnswer} />);
    const field = screen.getByRole("textbox", { name: "其他回答" });
    fireEvent.change(field, { target: { value: "下周三" } });
    fireEvent.keyDown(field, { key: "Enter" });
    expect(onAnswer).toHaveBeenCalledWith("a1", -1, "下周三");
  });

  test("an answered ask is the question and the answer, with nothing to press", () => {
    const done: Ask = { ...ask, state: "answered", answer: { kind: "option", option_index: 0 } };
    render(<AskCard ask={done} />);
    expect(screen.getByText("合并 PR #41 并部署？")).toBeInTheDocument();
    expect(screen.getByText("合并并部署")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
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

  test("the question's first line is the heading; the rest renders as Markdown", () => {
    const md: Ask = { ...ask, question: "合并 **PR #41** 并部署？\n\n- 改：重试退避\n- 影响：relay 断 20 秒" };
    const { container } = render(<AskCard ask={md} />);
    expect(screen.getByRole("heading")).toHaveTextContent("合并 PR #41 并部署？");
    expect(container.querySelectorAll(".askbody li")).toHaveLength(2);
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
});
