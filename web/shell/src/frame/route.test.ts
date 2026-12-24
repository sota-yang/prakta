import { beforeEach, expect, test } from "vitest";
import { go, namesPane, paneStep, parseRoute, path, setParam } from "./route";

beforeEach(() => window.history.replaceState(null, "", "#/"));

test("ids keep their slashes and question marks", () => {
  const to = path("v", "a/b", "x?y");
  expect(parseRoute(`#/${to}`)).toMatchObject({ page: "v", args: ["a/b", "x?y"] });
  expect(parseRoute("")).toMatchObject({ page: "today", args: [] });
});

test("an address with a stray percent sign is still read", () => {
  expect(parseRoute("#/t/100%")).toMatchObject({ page: "t", args: ["100%"] });
});

test("an address says whether something is open beside the page", () => {
  const named = ["#/r/x/files", "#/b/cs/memory/a.md", "#/t/a?open=trace", "#/b/cs?open=o:1"];
  expect(named.filter((hash) => !namesPane(hash))).toEqual([]);
  expect(["#/r/x", "#/b/cs/memory", "#/skills", "#/skills/cs%3Aops", "#/t/a", "#/plugins/news", ""].filter((hash) => namesPane(hash))).toEqual([]);
});

test("opening something beside a page is a step of its own, and stays one when it changes", () => {
  go("r/x");
  expect(paneStep.here()).toBe(false);
  go("r/x/files");
  expect(paneStep.here()).toBe(true);
  go("r/x/files?file=a.py", { replace: true });
  expect(paneStep.here()).toBe(true);
  // Another page that has something open is no step of this one.
  go("b/cs/memory/a.md");
  expect(paneStep.here()).toBe(false);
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
