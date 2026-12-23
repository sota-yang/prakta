import { ApiError } from "../api/client";
import type { MergeResult } from "../api/types";

export type MergeOutcome =
  | { kind: "merged"; via?: string | null }
  | { kind: "conflict"; files: string[] }
  | { kind: "dirty"; sides: Array<{ where: string; files: string[] }> }
  | { kind: "busy"; sessionId?: string }
  | { kind: "refused"; message: string }
  | { kind: "offline" }
  | { kind: "failed"; message: string };

const WHERE: ReadonlyArray<readonly [string, string]> = [
  ["branch", "这个分支的目录"],
  ["main", "你自己的目录"],
  ["base", "另一个用着目标分支的目录"],
];

/** A merge call's result or refusal as what the owner should know. */
export function mergeOutcome(result: MergeResult | null, error?: unknown): MergeOutcome {
  if (result) return result.merged ? { kind: "merged", via: result.via } : { kind: "conflict", files: result.conflicts ?? [] };
  if (!(error instanceof ApiError)) return { kind: "failed", message: "" };
  const detail = error.details[0] ?? {};
  switch (error.code) {
    case "dirty":
      return {
        kind: "dirty",
        sides: WHERE.flatMap(([side, where]) =>
          Array.isArray(detail[side]) && detail[side].length ? [{ where, files: (detail[side] as unknown[]).map(String) }] : [],
        ),
      };
    case "busy":
      return { kind: "busy", sessionId: typeof detail.session_id === "string" ? detail.session_id : undefined };
    case "merge_refused":
      return { kind: "refused", message: error.message };
    case "machine_offline":
      return { kind: "offline" };
    default:
      return error.status === 503 ? { kind: "offline" } : { kind: "failed", message: error.message };
  }
}
