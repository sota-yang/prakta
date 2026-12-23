import { describe, expect, test } from "vitest";
import type { SessionEntry } from "../api/types";
import { changeNotes, splitChanges } from "./changeNotes";

const said = (text: string, id = text): SessionEntry => ({ id, kind: "message", text, speaker: { kind: "worker" } }) as unknown as SessionEntry;

describe("splitChanges", () => {
  test("lifts the closing block out of the reply", () => {
    const r = splitChanges("修好了。\n\n```changes\nrelay/forward.py: 重试改成退避\n- `tests/test_retry.py`：加了三个用例\n```");
    expect(r.text).toBe("修好了。");
    expect(r.notes).toEqual([
      { path: "relay/forward.py", why: "重试改成退避" },
      { path: "tests/test_retry.py", why: "加了三个用例" },
    ]);
  });
  test("a block still being written is hidden from its first line", () => {
    const r = splitChanges("修好了。\n```changes\nrelay/forw");
    expect(r).toEqual({ text: "修好了。", notes: [] });
  });
  test("text after the block stays", () => {
    expect(splitChanges("前\n```changes\na.py: x\n```\n后").text).toBe("前\n后");
  });
  test("other code blocks and the plain word are left alone", () => {
    const text = "```diff\n- a: b\n```\nchanges: none";
    expect(splitChanges(text)).toEqual({ text, notes: [] });
  });
});

test("the latest reason for each file wins; an empty one does not replace it", () => {
  const why = changeNotes([
    said("```changes\na.py: 先这样\nb.py: 不变\n```"),
    said("```changes\na.py: 后来这样\nb.py:\n```"),
  ]);
  expect([...why]).toEqual([
    ["a.py", "后来这样"],
    ["b.py", "不变"],
  ]);
});
