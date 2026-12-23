import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { Tabs, TopBar, type TabInfo } from "./Tabs";

const tabs: TabInfo[] = [
  { key: "home", title: "新对话", icon: "edit", pinned: true, count: 2 },
  { key: "s:w502", title: "fix-502", state: "wait", mono: true },
  { key: "usage", title: "用量", icon: "bars" },
];

describe("Tabs", () => {
  test("renders all tabs with active state and pinning", () => {
    render(<Tabs tabs={tabs} activeKey="s:w502" onGo={() => {}} onClose={() => {}} onNew={() => {}} />);
    expect(screen.getByText("新对话")).toBeInTheDocument();
    expect(screen.getByText("fix-502")).toBeInTheDocument();
    expect(document.querySelector(".tab.on")).toHaveTextContent("fix-502");
    // Pinned home has no close affordance.
    const homeTab = screen.getByText("新对话").closest(".tab")!;
    expect(homeTab.querySelector(".x")).toBeNull();
    expect(screen.getAllByRole("button", { name: /关闭/ }).length).toBe(2);
  });

  test("clicking a tab navigates; close reports key", () => {
    const onGo = vi.fn();
    const onClose = vi.fn();
    render(<Tabs tabs={tabs} activeKey="home" onGo={onGo} onClose={onClose} onNew={() => {}} />);
    fireEvent.click(screen.getByText("用量"));
    expect(onGo).toHaveBeenCalledWith("usage");
    fireEvent.click(screen.getByRole("button", { name: "关闭 fix-502" }));
    expect(onClose).toHaveBeenCalledWith("s:w502");
  });

  test("middle click closes a non-pinned tab", () => {
    const onClose = vi.fn();
    render(<Tabs tabs={tabs} activeKey="home" onGo={() => {}} onClose={onClose} onNew={() => {}} />);
    const tab = screen.getByText("用量").closest(".tab")!;
    tab.dispatchEvent(new MouseEvent("auxclick", { button: 1, bubbles: true }));
    expect(onClose).toHaveBeenCalledWith("usage");
  });
});

describe("TopBar", () => {
  test("a narrow window has one bar: the drawer, where you are, a new conversation", () => {
    const onSide = vi.fn();
    const onGo = vi.fn();
    render(<TopBar tabs={[tabs[1]!]} activeKey="s:w502" onGo={onGo} onSide={onSide} />);
    fireEvent.click(screen.getByRole("button", { name: "菜单" }));
    expect(onSide).toHaveBeenCalled();
    expect(screen.getByText("fix-502")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "新对话" }));
    expect(onGo).toHaveBeenCalledWith("home");
  });

  test("several open views turn the title into a switcher; home needs no way to itself", () => {
    const onGo = vi.fn();
    render(<TopBar tabs={tabs} activeKey="home" onGo={onGo} onSide={() => {}} />);
    fireEvent.change(screen.getByRole("combobox", { name: "已打开的页面" }), { target: { value: "usage" } });
    expect(onGo).toHaveBeenCalledWith("usage");
    expect(screen.queryByRole("button", { name: "新对话" })).toBeNull();
  });
});

describe("Tabs overflow", () => {
  /** jsdom has no layout: fake a strip that overflows only when `over` is set. */
  function withOverflow(over: boolean) {
    const sp = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollWidth");
    const cp = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");
    Object.defineProperty(HTMLElement.prototype, "scrollWidth", {
      configurable: true,
      get() {
        return this.classList?.contains("tabstrip") ? (over ? 900 : 300) : (sp?.get?.call(this) ?? 0);
      },
    });
    Object.defineProperty(HTMLElement.prototype, "clientWidth", {
      configurable: true,
      get() {
        return this.classList?.contains("tabstrip") ? 300 : (cp?.get?.call(this) ?? 0);
      },
    });
    return () => {
      if (sp) Object.defineProperty(HTMLElement.prototype, "scrollWidth", sp);
      if (cp) Object.defineProperty(HTMLElement.prototype, "clientWidth", cp);
    };
  }

  test("the strip is a tablist and shows 全部标签 only when it overflows", () => {
    const restore = withOverflow(false);
    try {
      render(<Tabs tabs={tabs} activeKey="home" onGo={() => {}} onClose={() => {}} onNew={() => {}} />);
      expect(screen.getByRole("tablist")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "全部标签" })).toBeNull();
    } finally {
      restore();
    }
    const restore2 = withOverflow(true);
    try {
      render(<Tabs tabs={tabs} activeKey="home" onGo={() => {}} onClose={() => {}} onNew={() => {}} />);
      expect(screen.getByRole("button", { name: "全部标签" })).toBeInTheDocument();
    } finally {
      restore2();
    }
  });

  test("the overflow list searches, switches and closes tabs", () => {
    const restore = withOverflow(true);
    const onGo = vi.fn();
    const onClose = vi.fn();
    try {
      render(<Tabs tabs={tabs} activeKey="home" onGo={onGo} onClose={onClose} onNew={() => {}} />);
      fireEvent.click(screen.getByRole("button", { name: "全部标签" }));
      const dialog = screen.getByRole("dialog", { name: "全部标签" });
      expect(dialog.textContent).toContain("fix-502");
      fireEvent.change(screen.getByLabelText("搜索标签"), { target: { value: "用量" } });
      expect(dialog.textContent).toContain("用量");
      expect(dialog.textContent).not.toContain("fix-502");
      fireEvent.click(dialog.querySelector(".tabrow-go")!);
      expect(onGo).toHaveBeenCalledWith("usage");
      expect(screen.queryByRole("dialog", { name: "全部标签" })).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "全部标签" }));
      const closeBtn = screen.getByRole("dialog", { name: "全部标签" }).querySelector<HTMLButtonElement>(".tabrow-x")!;
      fireEvent.click(closeBtn);
      expect(onClose).toHaveBeenCalledWith("s:w502");
    } finally {
      restore();
    }
  });
});

describe("Tabs scroll stability", () => {
  test("re-rendering the same tabs keeps the owner's scroll position", () => {
    const { rerender } = render(<Tabs tabs={tabs} activeKey="home" onGo={() => {}} onClose={() => {}} onNew={() => {}} />);
    const strip = document.querySelector<HTMLElement>(".tabstrip")!;
    strip.scrollLeft = 40;
    rerender(<Tabs tabs={tabs.map((t) => ({ ...t, count: t.count }))} activeKey="home" onGo={() => {}} onClose={() => {}} onNew={() => {}} />);
    expect(strip.scrollLeft).toBe(40);
  });
});
