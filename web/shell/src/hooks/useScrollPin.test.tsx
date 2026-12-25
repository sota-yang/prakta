import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { useScrollPin } from "./useScrollPin";

afterEach(() => vi.unstubAllGlobals());

function List({ grew }: { grew: number }) {
  const { ref, measure } = useScrollPin(grew);
  return (
    <div role="log" ref={ref} onScroll={measure}>
      <div>
        <button type="button" aria-expanded={false} />
      </div>
    </div>
  );
}

function setUp() {
  let sized = () => {};
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(told: () => void) {
        sized = told;
      }
      observe() {}
      disconnect() {}
    },
  );
  const { rerender } = render(<List grew={0} />);
  const list = screen.getByRole("log");
  let height = 500;
  let top = 0;
  Object.defineProperty(list, "scrollHeight", { get: () => height });
  Object.defineProperty(list, "clientHeight", { value: 100 });
  Object.defineProperty(list, "scrollTop", { get: () => top, set: (to: number) => (top = Math.min(to, height - 100)) });
  return {
    list,
    /** The gap below what is seen, after `n` more pixels of content. */
    says: (n: number) => {
      height += n;
      rerender(<List grew={height} />);
      return height - 100 - top;
    },
    /** The same for what comes without words, such as a picture. */
    grows: (n: number) => {
      height += n;
      sized();
      return height - 100 - top;
    },
    /** Grows before anyone is told. */
    swells: (n: number) => (height += n),
    scroll: (to: number) => {
      list.scrollTop = to;
      fireEvent.scroll(list);
    },
  };
}

test("a growing list stays at its end while the reader is there, and where they are when they read up", () => {
  const { says, grows, scroll } = setUp();
  expect(says(100)).toBe(0);
  expect(grows(150)).toBe(0);
  scroll(100);
  expect(says(100)).toBe(650);
  expect(grows(100)).toBe(750);
  scroll(830);
  expect(says(100)).toBe(0);
});

test("a scroll that is told late is not taken for reading up", () => {
  const { list, grows, swells } = setUp();
  expect(grows(100)).toBe(0);
  swells(200);
  fireEvent.scroll(list);
  expect(grows(0)).toBe(0);
});

test("what is unfolded at the end stays where it is, until the end is seen again", () => {
  const { grows, scroll, says } = setUp();
  expect(grows(0)).toBe(0);
  fireEvent.click(screen.getByRole("button"));
  expect(grows(300)).toBe(300);
  expect(says(50)).toBe(350);
  scroll(750);
  expect(says(50)).toBe(0);
});
