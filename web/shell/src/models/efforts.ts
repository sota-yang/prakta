import type { Effort } from "../api/types";

/** Offered for every model; one a model does not know becomes the nearest it does, on the server. */
export const EFFORTS: ReadonlyArray<readonly [Effort, string]> = [
  ["low", "低"],
  ["medium", "中"],
  ["high", "高"],
  ["xhigh", "极高"],
  ["max", "最高"],
];

export const effortName = (effort: Effort | null | undefined): string =>
  EFFORTS.find(([id]) => id === effort)?.[1] ?? { minimal: "最低", ultra: "超强" }[String(effort)] ?? "";
