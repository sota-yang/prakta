import { describe, expect, test } from "vitest";
import { changesOfPatch, changesOfText, textChanges } from "./diff";

const TEXT = `commit 1
diff --git a/SOUL.md b/SOUL.md
index 1..2 100644
--- a/SOUL.md
+++ b/SOUL.md
@@ -3,2 +3,3 @@ ## 怎么回
 先回一句
-再去查
+去查日志
+再回客户
diff --git a/old.md b/old.md
deleted file mode 100644
--- a/old.md
+++ /dev/null
@@ -1 +0,0 @@
-没用了
\\ No newline at end of file
`;

test("a git text is read file by file, lines numbered as they stand", () => {
  const [soul, old] = changesOfText(TEXT);
  expect(soul).toMatchObject({ path: "SOUL.md", added: 2, removed: 1, gone: false });
  expect(soul!.lines.map((l) => [l.kind, l.line, l.text])).toEqual([
    ["hunk", undefined, "第 3 行起  ## 怎么回"],
    ["context", 3, "先回一句"],
    ["remove", 4, "再去查"],
    ["add", 4, "去查日志"],
    ["add", 5, "再回客户"],
  ]);
  expect(old).toMatchObject({ path: "old.md", removed: 1, gone: true });
  expect(old!.lines).toHaveLength(2);
});

test("a plugin's patch reads the same way", () => {
  const file = changesOfPatch({ path: "a.py", additions: 1, deletions: 0, patch: "--- a/a.py\n+++ b/a.py\n@@ -9,0 +10 @@\n+x = 1\n" } as never);
  expect(file.lines).toEqual([
    { kind: "hunk", text: "第 10 行起" },
    { kind: "add", text: "x = 1", line: 10, side: "new" },
  ]);
});

describe("two texts line by line", () => {
  test("changed lines are told under the heading they stand under", () => {
    expect(textChanges("## 怎么回\n- 先查\n- 说短话\n", "## 怎么回\n- 说短话\n- 先回一句\n\n## 不做\n- 退款\n")).toEqual([
      { under: "怎么回", gone: ["- 先查"], added: [] },
      { under: "怎么回", gone: [], added: ["- 先回一句", "## 不做", "- 退款"] },
    ]);
  });

  test("a line written anew is one change, and an empty text a whole one", () => {
    expect(textChanges("a\nb\nc", "a\nB\nc")).toEqual([{ under: "", gone: ["b"], added: ["B"] }]);
    expect(textChanges("", "a\nb")).toEqual([{ under: "", gone: [], added: ["a", "b"] }]);
    expect(textChanges("a\n", "a")).toEqual([]);
  });
});
