import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { useScrollPin } from "./useScrollPin";

function List({ grew }: { grew: number }) {
  const { ref, measure } = useScrollPin(grew);
  return <div role="log" ref={ref} onScroll={measure} />;
}

test("a growing list stays at its end while the reader is there, and where they are when they read up", () => {
  const { rerender } = render(<List grew={0} />);
  const list = screen.getByRole("log");
  let height = 500;
  Object.defineProperty(list, "scrollHeight", { get: () => height });
  Object.defineProperty(list, "clientHeight", { value: 100 });
  const grow = (n: number) => {
    height = n;
    rerender(<List grew={n} />);
    return list.scrollTop;
  };
  const scroll = (top: number) => {
    list.scrollTop = top;
    fireEvent.scroll(list);
  };
  expect(grow(600)).toBe(600);
  scroll(100);
  expect(grow(700)).toBe(100);
  scroll(580);
  expect(grow(800)).toBe(800);
});
