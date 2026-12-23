import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { useState } from "react";
import { WorkBlock } from "./WorkBlock";
import { useMemorySet } from "../hooks/useMemorySet";

function BlockHarness({ live: _live }: { live: boolean }) {
  const memory = useMemorySet();
  const key = "s1:0";
  // Orca rule: every block starts collapsed (one-line status), live or
  // finished; only an explicit open reveals its steps.
  const open = memory.has(key);
  const [extra, setExtra] = useState(0);
  return (
    <>
      <WorkBlock
        blockKey={key}
        live={_live}
        duration="6 分钟"
        steps={[{ name: "Bash", arg: "make check", status: "completed", result: "42 passed" }]}
        open={open}
        onToggle={(next) => {
          if (next) memory.add(key);
          else memory.remove(key);
        }}
      />
      <button type="button" onClick={() => setExtra((n) => n + 1)}>
        update {extra}
      </button>
    </>
  );
}

describe("work block disclosure memory", () => {
  test("finished block starts closed and remembers opening across updates", () => {
    render(<BlockHarness live={false} />);
    const details = document.querySelector("details.wk") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    fireEvent.click(screen.getByText("运行 1 条命令"));
    expect(details.open).toBe(true);
    // Re-render from an unrelated parent update must not collapse it.
    fireEvent.click(screen.getByRole("button", { name: /update/ }));
    expect((document.querySelector("details.wk") as HTMLDetailsElement).open).toBe(true);
  });

  test("live block starts collapsed and remembers opening", () => {
    render(<BlockHarness live />);
    const details = document.querySelector("details.wk") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    fireEvent.click(document.querySelector("summary")!);
    expect(details.open).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: /update/ }));
    expect((document.querySelector("details.wk") as HTMLDetailsElement).open).toBe(true);
  });

  test("useMemorySet tracks keys independently", () => {
    function H() {
      const m = useMemorySet();
      return (
        <>
          <button type="button" onClick={() => m.add("a")}>a</button>
          <button type="button" onClick={() => m.add("b")}>b</button>
          <span>{[...m.values].sort().join(",")}</span>
        </>
      );
    }
    render(<H />);
    fireEvent.click(screen.getByRole("button", { name: "a" }));
    fireEvent.click(screen.getByRole("button", { name: "b" }));
    expect(screen.getByText("a,b")).toBeInTheDocument();
  });
});
