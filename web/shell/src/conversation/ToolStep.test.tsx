import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { afterAll, beforeAll, expect, test } from "vitest";
import type { ToolCall } from "../api/types";
import { click } from "../test/user";
import { editDiff, ToolStep } from "./ToolStep";

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterAll(() => server.close());

const lines = (n: number) => Array.from({ length: n }, (_, i) => `line ${i + 1}`).join("\n");

async function open(call: Partial<ToolCall>) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ToolStep call={{ name: "Bash", arg: "make check", status: "completed", ...call }} source={{ sessionId: "w1", seq: 3, index: 1 }} />
    </QueryClientProvider>,
  );
  await click(screen.getByRole("button", { expanded: false }));
}

test("a failed step says so and shows its error without the tags", async () => {
  await open({ status: "error", result: "<tool_use_error>exit 2: 3 failed</tool_use_error>", input: { command: "make check" } });
  expect(screen.getByRole("button", { expanded: true })).toHaveTextContent("没成功");
  expect(screen.getByText("exit 2: 3 failed")).toBeInTheDocument();
});

test("a long result is folded; the whole of a cut one is fetched when it is opened", async () => {
  server.use(
    http.get("*/api/sessions/w1/entries/3/tools/1", () =>
      HttpResponse.json({ name: "Grep", arg: "retry", status: "completed", result: lines(30), result_lines: 30, input: { pattern: "retry", path: "relay/" } }),
    ),
  );
  await open({ name: "Grep", arg: "retry", result: "line 1…", result_lines: 30, cut: true, input: { pattern: "retry" } });
  expect(await screen.findByText(/path: relay\//)).toBeInTheDocument();
  expect(screen.queryByText(/line 13/)).not.toBeInTheDocument();
  await click(screen.getByRole("button", { name: "显示全部 30 行" }));
  expect(screen.getByText(/line 30/)).toBeInTheDocument();
});

test("an edit shows what it changed, whatever the engine calls its input", () => {
  const changed = (name: string, input: Record<string, unknown>) => editDiff(name, input)?.lines.map((l) => `${l.kind} ${l.text}`);
  expect(changed("Edit", { file_path: "a.py", old_string: "n = 5", new_string: "n = 3" })).toEqual(["remove n = 5", "add n = 3"]);
  expect(changed("Write", { file_path: "a.py", content: "x\ny\n" })).toEqual(["add x", "add y"]);
  expect(editDiff("Edit", { path: "a.py", changes: [{ diff: "@@ -1 +1 @@\n-a\n+b" }] })).toMatchObject({ path: "a.py", added: 1, removed: 1 });
  expect(editDiff("Bash", { command: "ls" })).toBeNull();
});
