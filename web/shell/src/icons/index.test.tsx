import { render } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { Icon, type IconName } from "./index";

describe("Icon", () => {
  test("unknown names fall back to the dot instead of throwing", () => {
    const { container } = render(<Icon name={"nope" as IconName} />);
    expect(container.querySelector("svg")).not.toBeNull();
    expect(container.textContent).toBe("");
  });

  test("known names still render their glyph", () => {
    const { container } = render(<Icon name="cc" />);
    expect(container.querySelector("path")).not.toBeNull();
  });
});
