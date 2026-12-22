import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { StateGlyph } from "./StateGlyph";

describe("StateGlyph", () => {
  test.each([
    ["waiting", "等待处理"],
    ["running", "运行中"],
    ["failed", "失败"],
    ["done", "已完成"],
    ["cancelled", "已取消"],
    ["interrupted", "已中断"],
    ["idle", "空闲"],
  ] as const)("%s has an accessible state name", (state, label) => {
    render(<StateGlyph state={state} />);
    const glyph = screen.getByRole("img", { name: label });
    expect(glyph).toHaveClass("st");
    if (state === "done") expect(glyph.querySelector("svg")).not.toBeNull();
  });
});
