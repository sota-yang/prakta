import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { Tabs, type TabInfo } from "./Tabs";

const tabs: TabInfo[] = [
  { key: "home", title: "总览", icon: "inbox", pinned: true, count: 2 },
  { key: "s:w502", title: "fix-502", state: "wait", mono: true },
  { key: "usage", title: "用量", icon: "bars" },
];

describe("Tabs", () => {
  test("renders all tabs with active state and pinning", () => {
    render(<Tabs tabs={tabs} activeKey="s:w502" mobile={false} onGo={() => {}} onClose={() => {}} onNew={() => {}} onSide={() => {}} onPalette={() => {}} onHome={() => {}} />);
    expect(screen.getByText("总览")).toBeInTheDocument();
    expect(screen.getByText("fix-502")).toBeInTheDocument();
    expect(document.querySelector(".tab.on")).toHaveTextContent("fix-502");
    // Pinned home has no close affordance.
    const homeTab = screen.getByText("总览").closest(".tab")!;
    expect(homeTab.querySelector(".x")).toBeNull();
    expect(screen.getAllByRole("button", { name: /关闭/ }).length).toBe(2);
  });

  test("clicking a tab navigates; close reports key", () => {
    const onGo = vi.fn();
    const onClose = vi.fn();
    render(<Tabs tabs={tabs} activeKey="home" mobile={false} onGo={onGo} onClose={onClose} onNew={() => {}} onSide={() => {}} onPalette={() => {}} onHome={() => {}} />);
    fireEvent.click(screen.getByText("用量"));
    expect(onGo).toHaveBeenCalledWith("usage");
    fireEvent.click(screen.getByRole("button", { name: "关闭 fix-502" }));
    expect(onClose).toHaveBeenCalledWith("s:w502");
  });

  test("middle click closes a non-pinned tab", () => {
    const onClose = vi.fn();
    render(<Tabs tabs={tabs} activeKey="home" mobile={false} onGo={() => {}} onClose={onClose} onNew={() => {}} onSide={() => {}} onPalette={() => {}} onHome={() => {}} />);
    const tab = screen.getByText("用量").closest(".tab")!;
    tab.dispatchEvent(new MouseEvent("auxclick", { button: 1, bubbles: true }));
    expect(onClose).toHaveBeenCalledWith("usage");
  });

  test("mobile renders the single top bar with menu and home shortcut", () => {
    render(<Tabs tabs={tabs} activeKey="s:w502" mobile onGo={() => {}} onClose={() => {}} onNew={() => {}} onSide={() => {}} onPalette={() => {}} onHome={() => {}} />);
    expect(screen.getByRole("button", { name: "菜单" })).toBeInTheDocument();
    expect(screen.getByText("fix-502")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "总览" })).toBeInTheDocument();
  });
});
