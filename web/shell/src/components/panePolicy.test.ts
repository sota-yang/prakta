import { describe, expect, test } from "vitest";
import {
  paneCoexistsWithSplit,
  panelFloats,
  splitAllowed,
  WIDTH_CONST,
} from "./panePolicy";

describe("width thresholds", () => {
  test("mobile boundary is 820 inclusive", () => {
    expect(WIDTH_CONST.MOBILE).toBe(820);
    expect(splitAllowed(820)).toBe(false);
    expect(splitAllowed(821)).toBe(false);
    expect(splitAllowed(1100)).toBe(true);
  });

  test("split opens inline only at >= 1100", () => {
    expect(splitAllowed(1099)).toBe(false);
    expect(splitAllowed(1100)).toBe(true);
  });

  test("the panel floats over the conversation below 1240", () => {
    expect(panelFloats(1239)).toBe(true);
    expect(panelFloats(1240)).toBe(false);
  });

  test("split and right pane coexist only at >= 1560", () => {
    expect(paneCoexistsWithSplit(1559)).toBe(false);
    expect(paneCoexistsWithSplit(1560)).toBe(true);
    expect(paneCoexistsWithSplit(1680)).toBe(true);
  });
});
