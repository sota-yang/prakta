import { fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test } from "vitest";
import { renderApp } from "../test/renderApp";
import { visit } from "../test/user";

let cleanup: (() => void) | undefined;
beforeEach(() => localStorage.clear());
afterEach(() => {
  cleanup?.();
  localStorage.clear();
});

const open = async (hash: string) => {
  cleanup?.();
  ({ cleanup } = await renderApp(hash));
};
const edge = (name: string) => screen.findByRole("separator", { name });
const app = () => document.getElementById("app")!.style.getPropertyValue("--side-w");
const pane = () => document.getElementById("panel")!.style.getPropertyValue("--pane-w");

test("a column is made wider with the arrow keys, stays so, and gets its own width back", async () => {
  await open("#/t/k-quota?open=all");
  fireEvent.keyDown(await edge("左栏宽度"), { key: "ArrowRight" });
  fireEvent.keyDown(await edge("右栏宽度"), { key: "ArrowLeft" });
  expect(app()).toBe("300px");
  expect(pane()).toContain("424px");
  expect(await edge("右栏宽度")).toHaveAttribute("aria-valuenow", "424");

  await open("#/t/k-quota?open=all");
  await edge("右栏宽度");
  expect(app()).toBe("300px");
  expect(pane()).toContain("424px");

  fireEvent.doubleClick(await edge("左栏宽度"));
  fireEvent.doubleClick(await edge("右栏宽度"));
  expect(app()).toBe("");
  expect(pane()).toBe("");
});

test("a column stays within what can be read, and a page without one has no edge for it", async () => {
  await open("#/t/k-quota?open=all");
  for (let i = 0; i < 20; i++) fireEvent.keyDown(await edge("左栏宽度"), { key: "ArrowLeft" });
  expect(app()).toBe("220px");
  await visit("#/plugins");
  expect(screen.queryByRole("separator", { name: "右栏宽度" })).not.toBeInTheDocument();
});
