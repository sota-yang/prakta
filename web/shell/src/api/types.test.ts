import { expect, test } from "vitest";
import { plainSummary } from "./types";

test("a line of Markdown is shown without its marks, and names keep their underscores", () => {
  expect(plainSummary("\n## **做了** 改 `max_connections` 和 PRAKTA_TEST_DATABASE_URL，_先不合_")).toBe("做了 改 max_connections 和 PRAKTA_TEST_DATABASE_URL，先不合");
  expect(plainSummary("- [PR](https://example.com) 已合并\n下一行")).toBe("PR 已合并");
});
