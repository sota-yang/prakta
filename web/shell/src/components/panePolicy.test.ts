import { describe, expect, test } from "vitest";
import {
  paneCoexistsWithSplit,
  shouldAutoOpenPane,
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

  test("pane auto-open needs >= 1180", () => {
    const base = { noAuto: false, sticky: false };
    expect(shouldAutoOpenPane({ ...base, isWorker: true, width: 1179 })).toBe(false);
    expect(shouldAutoOpenPane({ ...base, isWorker: true, width: 1180 })).toBe(true);
  });

  test("closed-once worker pane stays closed until explicit context", () => {
    expect(
      shouldAutoOpenPane({ isWorker: true, width: 1440, noAuto: true, sticky: false }),
    ).toBe(false);
  });

  test("plain sessions only open when sticky", () => {
    expect(
      shouldAutoOpenPane({ isWorker: false, width: 1440, noAuto: false, sticky: false }),
    ).toBe(false);
    expect(
      shouldAutoOpenPane({ isWorker: false, width: 1440, noAuto: false, sticky: true }),
    ).toBe(true);
  });

  test("split and right pane coexist only at >= 1560", () => {
    expect(paneCoexistsWithSplit(1559)).toBe(false);
    expect(paneCoexistsWithSplit(1560)).toBe(true);
    expect(paneCoexistsWithSplit(1680)).toBe(true);
  });
});
