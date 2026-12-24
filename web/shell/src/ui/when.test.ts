import { expect, test } from "vitest";
import { dayName, longDay, shortWhen } from "./when";

const now = new Date(2026, 11, 23, 9, 30);
const at = (...parts: [number, number, number, number?, number?]) => new Date(...parts).toISOString();

test("a time is as short as it stays clear", () => {
  expect(shortWhen(at(2026, 11, 23, 0, 5), now)).toBe("00:05");
  expect(shortWhen(at(2026, 11, 22, 23, 59), now)).toBe("昨天");
  expect(shortWhen(at(2026, 11, 20, 12), now)).toBe("周日");
  expect(shortWhen(at(2026, 11, 3, 12), now)).toBe("12 月 3 日");
  expect(shortWhen(at(2025, 11, 3, 12), now)).toBe("2025 年 12 月 3 日");
  expect(shortWhen(null, now)).toBe("");
});

test("days fall under ever wider headings", () => {
  const days = [23, 22, 18, 1].map((d) => dayName(at(2026, 11, d, 12), now));
  expect([...days, dayName(at(2026, 9, 1, 12), now)]).toEqual(["今天", "昨天", "最近 7 天", "最近 30 天", "更早"]);
  expect(longDay(now)).toBe("12 月 23 日，星期三");
});
