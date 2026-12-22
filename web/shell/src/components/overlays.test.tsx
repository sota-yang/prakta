import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { useMenu } from "./Menu";
import { Palette } from "./Palette";

function MenuHarness() {
  const menuState = useMenu();
  return (
    <>
      <button
        type="button"
        onClick={(e) => {
          e.currentTarget.focus();
          menuState.open(e.currentTarget, [
            { label: "第一项", onPick: vi.fn() },
            { label: "第二项", onPick: vi.fn() },
          ]);
        }}
      >
        打开菜单
      </button>
      {menuState.menu}
    </>
  );
}

describe("overlay keyboard focus", () => {
  test("Menu focuses its first item, arrows move, and Escape returns focus", async () => {
    render(<MenuHarness />);
    const opener = screen.getByRole("button", { name: "打开菜单" });
    fireEvent.click(opener);
    const first = await screen.findByRole("menuitem", { name: "第一项" });
    const second = screen.getByRole("menuitem", { name: "第二项" });
    await waitFor(() => expect(first).toHaveFocus());
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(second).toHaveFocus();
    fireEvent.keyDown(second, { key: "Escape" });
    await waitFor(() => expect(opener).toHaveFocus());
  });

  test("Menu closes when the route changes under it", async () => {
    render(<MenuHarness />);
    fireEvent.click(screen.getByRole("button", { name: "打开菜单" }));
    await screen.findByRole("menu");
    fireEvent(window, new HashChangeEvent("hashchange"));
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
  });

  test("Palette returns focus to its opener after Escape", async () => {
    function PaletteHarness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button
            type="button"
            onClick={(e) => {
              e.currentTarget.focus();
              setOpen(true);
            }}
          >
            搜索
          </button>
          {open ? <Palette items={[]} onClose={() => setOpen(false)} /> : null}
        </>
      );
    }
    render(<PaletteHarness />);
    const opener = screen.getByRole("button", { name: "搜索" });
    fireEvent.click(opener);
    const input = await screen.findByPlaceholderText("找对话、分支、Bot");
    await waitFor(() => expect(input).toHaveFocus());
    fireEvent.keyDown(input, { key: "Escape" });
    await waitFor(() => expect(opener).toHaveFocus());
  });
});

describe("palette rows", () => {
  const row = (label: string, id?: string) => ({
    id,
    group: "文件",
    icon: null,
    label,
    hay: label,
    top: true,
    onPick: vi.fn(),
  });

  test("rows named alike stay apart; rows for the same destination show once", () => {
    render(
      <Palette
        items={[
          row("__init__.py", "a/__init__.py"),
          row("__init__.py", "b/__init__.py"),
          row("设置", "view:set"),
          row("设置", "view:set"),
          row("无名"),
          row("无名"),
        ]}
        onClose={vi.fn()}
      />,
    );
    const names = [...document.querySelectorAll(".pal .nm")].map(
      (e) => e.textContent,
    );
    expect(names.filter((n) => n === "__init__.py")).toHaveLength(2);
    expect(names.filter((n) => n === "设置")).toHaveLength(1);
    expect(names.filter((n) => n === "无名")).toHaveLength(2);
  });
});
