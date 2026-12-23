import { describe, expect, test } from "vitest";
import { ApiError } from "../api/client";
import { parseTarget, projectError, targetHint } from "./addTarget";
import { mergeOutcome } from "./mergeOutcome";

describe("the one box that adds a project", () => {
  test("tells a checkout, a repository and a new name apart", () => {
    expect(parseTarget("~/src/relaydesk/")).toMatchObject({ kind: "path", name: "relaydesk", body: { path: "~/src/relaydesk/" } });
    expect(parseTarget("git@example.com:team/relaydesk.git")).toMatchObject({ kind: "clone", name: "relaydesk" });
    expect(parseTarget("https://example.com/relaydesk")).toMatchObject({ kind: "clone", name: "relaydesk" });
    expect(parseTarget("new-site")).toMatchObject({ kind: "new", body: { id: "new-site" } });
    expect(parseTarget("~")).toMatchObject({ kind: "bad" });
    expect(parseTarget("我的项目")).toMatchObject({ kind: "bad" });
    expect(parseTarget("  ")).toBeNull();
  });

  test("says before and after what it does", () => {
    expect(targetHint(parseTarget("new-site"), "new-site", "~/prakta-projects")).toBe("在 ~/prakta-projects/new-site 新建一个空仓库");
    expect(projectError(new ApiError(422, "invalid", "/x is not a git repository"))).toBe("这个目录不是 git 仓库");
    expect(projectError(new ApiError(503, "machine_offline", "x"))).toContain("没连上");
  });
});

test("a merge that did not happen says why, and where", () => {
  expect(mergeOutcome({ merged: true, via: "pr" } as never)).toEqual({ kind: "merged", via: "pr" });
  expect(mergeOutcome({ merged: false, conflicts: ["a.py"] } as never)).toEqual({ kind: "conflict", files: ["a.py"] });
  expect(mergeOutcome(null, new ApiError(409, "dirty", "x", [{ branch: ["a.py"], main: [] }]))).toEqual({
    kind: "dirty",
    sides: [{ where: "这个分支的目录", files: ["a.py"] }],
  });
  expect(mergeOutcome(null, new ApiError(409, "busy", "x", [{ session_id: "w1" }]))).toEqual({ kind: "busy", sessionId: "w1" });
  expect(mergeOutcome(null, new ApiError(503, "x", "x"))).toEqual({ kind: "offline" });
  expect(mergeOutcome(null, new Error("x"))).toEqual({ kind: "failed", message: "" });
});
