import type { CallContext, TraceStep } from "../api/types";

/** A step with what is part of it, and what of that failed. */
export interface TraceNode {
  step: TraceStep;
  under: TraceNode[];
  /** Failed steps under it, at any depth. */
  failures: number;
  /** Which model call of the Bot it is, from 1. */
  number?: number;
}

/** The rows as a tree; `failed` leaves the failed ones and what they are part of. */
export function traceTree(steps: readonly TraceStep[], failed = false): TraceNode[] {
  const nodes = new Map<string, TraceNode>(steps.map((step) => [step.id, { step, under: [], failures: 0 }]));
  const top: TraceNode[] = [];
  let calls = 0;
  for (const node of nodes.values()) {
    const over = node.step.parent ? nodes.get(node.step.parent) : undefined;
    if (node.step.kind === "model") node.number = ++calls;
    (over?.under ?? top).push(node);
  }
  const settle = (node: TraceNode): number => {
    node.failures = node.under.reduce((sum, one) => sum + settle(one), 0);
    return node.failures + (node.step.state === "failed" ? 1 : 0);
  };
  top.forEach(settle);
  if (!failed) return top;
  const left = (all: TraceNode[]): TraceNode[] =>
    all.filter((n) => n.failures || n.step.state === "failed").map((n) => ({ ...n, under: left(n.under) }));
  return left(top);
}

/** `0.3 秒`, `12 秒`, `3 分 5 秒`: as exact as it is worth. */
export function tookText(seconds: number | null | undefined): string {
  if (seconds == null) return "";
  if (seconds < 9.95) return `${Number(seconds.toFixed(1))} 秒`;
  const s = Math.round(seconds);
  if (s < 60) return `${s} 秒`;
  const [h, m] = [Math.floor(s / 3600), Math.floor((s % 3600) / 60)];
  if (h) return m ? `${h} 小时 ${m} 分` : `${h} 小时`;
  return s % 60 ? `${m} 分 ${s % 60} 秒` : `${m} 分`;
}

export type PartKind = CallContext["parts"][number]["kind"];

export const PART_NAMES: Record<PartKind, string> = {
  instructions: "提示词",
  tools: "工具定义",
  memory: "记忆",
  skills: "技能",
  messages: "收到的消息",
  replies: "Bot 的回复",
  results: "工具结果",
  summary: "上文总结",
  files: "重新读取的文件",
  notes: "系统备注",
};

export interface PartGroup {
  kind: PartKind;
  tokens: number;
  parts: CallContext["parts"];
}

/** What filled a context, the largest kind first. */
export function partGroups(parts: CallContext["parts"]): PartGroup[] {
  const groups = new Map<PartKind, PartGroup>();
  for (const part of parts) {
    const group = groups.get(part.kind) ?? { kind: part.kind, tokens: 0, parts: [] };
    group.tokens += part.tokens;
    group.parts.push(part);
    groups.set(part.kind, group);
  }
  return [...groups.values()].sort((a, b) => b.tokens - a.tokens);
}
