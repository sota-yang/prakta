import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { AppFrame, closedPane } from "./AppFrame";

const tabs = [{ key: "home", title: "新对话" }];
const sidebar = (
  <aside id="side">
    <button type="button" className="navitem">
      新对话
    </button>
    <button type="button">搜索</button>
  </aside>
);

function Frame({
  open,
  onOpenSide,
  paneOpen = false,
  onTogglePane = () => {},
}: {
  open: boolean;
  onOpenSide: () => void;
  paneOpen?: boolean;
  onTogglePane?: () => void;
}) {
  return (
    <AppFrame
      mode="simple"
      forceMobile
      sideOpen={open}
      pane={paneOpen ? { ...closedPane, open: true } : closedPane}
      splitId={null}
      tabs={tabs}
      activeKey="home"
      sidebar={sidebar}
      onGoTab={() => {}}
      onCloseTab={() => {}}
      onNew={() => {}}
      onTogglePane={onTogglePane}
      onOpenSide={onOpenSide}
      onBack={() => {}}
      mainPane={<div>main</div>}
      rightPane={paneOpen ? <div>right pane</div> : undefined}
    />
  );
}

describe("mobile sidebar frame", () => {
  test("closed drawer is inert and its menu button exposes state", () => {
    render(<Frame open={false} onOpenSide={() => {}} />);
    const side = document.getElementById("side")!;
    const menu = screen.getByRole("button", { name: "菜单" });
    expect(side).toHaveAttribute("inert");
    expect(side).toHaveAttribute("aria-hidden", "true");
    expect(menu).toHaveAttribute("aria-controls", "side");
    expect(menu).toHaveAttribute("aria-expanded", "false");
  });

  test("backdrop and Escape close without the pseudo-element overlay", () => {
    const onOpenSide = vi.fn();
    render(<Frame open onOpenSide={onOpenSide} />);
    expect(document.getElementById("side")).not.toHaveAttribute("inert");
    expect(screen.getByRole("button", { name: "菜单" })).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(document.querySelector(".side-scrim")!);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onOpenSide).toHaveBeenCalledTimes(2);
  });

  test("Escape closes the right sheet before the left drawer", () => {
    const onOpenSide = vi.fn();
    const onTogglePane = vi.fn();
    render(<Frame open onOpenSide={onOpenSide} paneOpen onTogglePane={onTogglePane} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onTogglePane).toHaveBeenCalledTimes(1);
    expect(onOpenSide).not.toHaveBeenCalled();
  });

  test("opening focuses the drawer and closing restores the menu button", async () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return <Frame open={open} onOpenSide={() => setOpen((v) => !v)} />;
    }
    render(<Harness />);
    const menu = screen.getByRole("button", { name: "菜单" });
    const first = document.querySelector<HTMLButtonElement>("#side .navitem")!;
    fireEvent.click(menu);
    await waitFor(() => expect(first).toHaveFocus());
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(menu).toHaveFocus());
  });
});
