import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { ReactNode } from "react";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import type { ToolCall } from "../api/types";
import { editDiff, StepLine } from "./ToolStep";

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterAll(() => server.close());

function wrap(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("StepLine", () => {
  test("a failed step is marked and shows its error without the tags", () => {
    const step: ToolCall = {
      name: "Bash",
      arg: "make check",
      status: "error",
      result: "<tool_use_error>exit 2: 3 failed</tool_use_error>",
      input: { command: "make check" },
    };
    const { container } = wrap(<StepLine step={step} />);
    const line = container.querySelector(".stp")!;
    expect(line.className).toContain("err");
    expect(screen.getByLabelText("失败")).toBeInTheDocument();
    expect(line.textContent).toContain("exit 2: 3 failed");
    expect(line.textContent).not.toContain("tool_use_error");
  });

  test("a completed step is not marked failed", () => {
    const { container } = wrap(<StepLine step={{ name: "Bash", arg: "ls", status: "completed", result: "a" }} />);
    expect(container.querySelector(".stp")!.className).not.toContain("err");
    expect(screen.queryByLabelText("失败")).toBeNull();
  });

  test("expands to the whole input and a folded result", () => {
    const result = Array.from({ length: 40 }, (_, i) => `line ${i + 1}`).join("\n");
    const step: ToolCall = {
      name: "Grep",
      arg: "retry",
      status: "completed",
      result,
      result_lines: 40,
      input: { pattern: "retry", path: "relay/", "-n": true },
    };
    wrap(<StepLine step={step} />);
    const head = screen.getByRole("button", { expanded: false });
    fireEvent.click(head);
    expect(head).toHaveAttribute("aria-expanded", "true");
    const input = document.querySelector(".tin")!;
    expect(input.textContent).toContain("pattern: retry");
    expect(input.textContent).toContain("path: relay/");
    const shown = document.querySelector(".tres pre")!;
    expect(shown.textContent).toContain("line 12");
    expect(shown.textContent).not.toContain("line 13");
    fireEvent.click(screen.getByRole("button", { name: "显示全部 40 行" }));
    expect(document.querySelector(".tres pre")!.textContent).toContain("line 40");
    fireEvent.click(screen.getByRole("button", { name: "收起" }));
    expect(document.querySelector(".tres pre")!.textContent).not.toContain("line 40");
  });

  test("a cut step fetches the whole call when opened", async () => {
    const whole = Array.from({ length: 30 }, (_, i) => `row ${i + 1}`).join("\n");
    server.use(
      http.get("*/api/sessions/w1/entries/3/tools/1", () =>
        HttpResponse.json({ name: "Bash", arg: "pytest", status: "completed", result: whole, result_lines: 30, input: { command: "pytest" } }),
      ),
    );
    const step: ToolCall = { name: "Bash", arg: "pytest", status: "completed", result: "row 1\nrow 2…", result_lines: 30, cut: true, input: { command: "pytest" } };
    wrap(<StepLine step={step} source={{ sessionId: "w1", seq: 3, index: 1 }} />);
    fireEvent.click(screen.getByRole("button", { expanded: false }));
    fireEvent.click(await screen.findByRole("button", { name: "显示全部 30 行" }));
    await waitFor(() => expect(document.querySelector(".tres pre")!.textContent).toContain("row 30"));
  });

  test("an edit shows a diff of what it replaced", () => {
    const step: ToolCall = {
      name: "Edit",
      arg: "relay/config.py",
      status: "completed",
      input: { file_path: "relay/config.py", old_string: "max_retries = 5", new_string: "max_retries = 3" },
    };
    const { container } = wrap(<StepLine step={step} />);
    fireEvent.click(screen.getByRole("button", { expanded: false }));
    expect(container.querySelector(".diff .d .tx")?.textContent).toBe("max_retries = 5");
    expect(container.querySelector(".diff .a .tx")?.textContent).toBe("max_retries = 3");
    expect(container.querySelector(".diff .fh2")?.textContent).toContain("relay/config.py");
  });
});

describe("editDiff", () => {
  test("Write adds every line; non-edit tools have none", () => {
    expect(editDiff("Write", { file_path: "a.py", content: "x\ny\n" })?.hunks.map((h) => h.text)).toEqual(["+x", "+y"]);
    expect(editDiff("Bash", { command: "ls" })).toBeNull();
  });
});
