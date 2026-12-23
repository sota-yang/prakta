import { beforeEach, expect, test } from "vitest";
import { go, parseRoute, path, setParam } from "./route";

beforeEach(() => window.history.replaceState(null, "", "#/"));

test("ids keep their slashes and question marks", () => {
  const to = path("v", "a/b", "x?y");
  expect(parseRoute(`#/${to}`)).toMatchObject({ page: "v", args: ["a/b", "x?y"] });
  expect(parseRoute("")).toMatchObject({ page: "today", args: [] });
});

test("what is open beside a page changes without a step to go back to", () => {
  go("t/a?out=1");
  const steps = window.history.length;
  setParam("out", "2");
  setParam("pane", "trace");
  expect(window.location.hash).toBe("#/t/a?out=2&pane=trace");
  setParam("out", null);
  setParam("pane", null);
  expect(window.location.hash).toBe("#/t/a");
  expect(window.history.length).toBe(steps);
});
