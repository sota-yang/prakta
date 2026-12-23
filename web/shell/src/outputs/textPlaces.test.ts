import { expect, test } from "vitest";
import { changedWords, findText } from "./textPlaces";

test("words are found across elements and line breaks", () => {
  const root = document.createElement("div");
  root.innerHTML = "<p>额度每天 <b>0 点</b>\n重置，按你的时区。</p>";
  expect(findText(root, "0 点重置")!.toString()).toBe("0 点\n重置");
  expect(findText(root, "每周")).toBeNull();
  expect(findText(root, "  ")).toBeNull();
});

test("what a new version changed, as it reads once rendered", () => {
  const before = "# 反馈\n\n- 额度\n\n| 事 | 数 |\n|---|---|\n| 额度 | 6 |\n";
  const after = "# 反馈\n\n- 额度\n- **充值**到账 [慢](http://x)\n\n| 事 | 数 |\n|---|---|\n| 额度 | 6 |\n| 充值 | 14 |\n";
  expect(changedWords(before, after)).toEqual(["充值到账 慢", "充值", "14"]);
  expect(changedWords(before, before)).toEqual([]);
});
