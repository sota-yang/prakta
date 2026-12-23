import { describe, expect, test } from "vitest";
import { readSections, withSection, writeSections } from "./soulSections";

const BODY = "先说一句。\n\n## 你是谁\n你是客服。\n\n## 怎么回\n- 说短话\n\n```md\n## 不是标题\n```\n";

describe("a Bot's instructions by heading", () => {
  test("words before the first heading stay apart; a heading in a code block is text", () => {
    expect(readSections(BODY)).toEqual([
      { title: "", text: "先说一句。" },
      { title: "你是谁", text: "你是客服。" },
      { title: "怎么回", text: "- 说短话\n\n```md\n## 不是标题\n```" },
    ]);
  });

  test("reading and writing back changes nothing", () => {
    const once = writeSections(readSections(BODY));
    expect(writeSections(readSections(once))).toBe(once);
    expect(readSections(once)).toEqual(readSections(BODY));
  });

  test("one section is replaced, added at the end, or dropped; the others keep their words", () => {
    expect(readSections(withSection(BODY, "你是谁", "你是管家。")).map((s) => s.text.slice(0, 5))).toEqual(["先说一句。", "你是管家。", "- 说短话"]);
    expect(readSections(withSection(BODY, "主人", "叫阿戴")).at(-1)).toEqual({ title: "主人", text: "叫阿戴" });
    expect(readSections(withSection(BODY, "你是谁", "", { drop: true })).map((s) => s.title)).toEqual(["", "怎么回"]);
    expect(withSection(BODY, "主人", "  ")).toBe(BODY);
  });
});
