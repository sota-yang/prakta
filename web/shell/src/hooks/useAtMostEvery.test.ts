import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useAtMostEvery } from "./useAtMostEvery";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

test("a value that keeps changing is shown now and then, and its last change always", () => {
  const { result, rerender } = renderHook(({ value }) => useAtMostEvery(value, 4000), { initialProps: { value: 0 } });
  const seen = new Set<number>();
  for (let i = 1; i <= 90; i++) {
    rerender({ value: i });
    act(() => void vi.advanceTimersByTime(100));
    seen.add(result.current);
  }
  expect(seen.size).toBeLessThanOrEqual(3);
  act(() => void vi.advanceTimersByTime(4000));
  expect(result.current).toBe(90);
});
