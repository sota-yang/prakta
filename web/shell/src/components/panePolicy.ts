// Width thresholds: below MOBILE the panel and the sidebar are sheets, below
// OVERLAY the panel floats over the work, and two conversations need SPLIT.
export const WIDTH_CONST = {
  MOBILE: 820,
  SPLIT: 1100,
  OVERLAY: 1240,
  SPLIT_PANE: 1560,
} as const;

/** Split opens inline only at >= 1100; below it the session opens as a view of its own. */
export function splitAllowed(width: number): boolean {
  return width >= WIDTH_CONST.SPLIT;
}

/** Split and side panel coexist only at >= 1560. */
export function paneCoexistsWithSplit(width: number): boolean {
  return width >= WIDTH_CONST.SPLIT_PANE;
}

/** A floating panel hides the conversation, so coming back to one never reopens it. */
export function panelFloats(width: number): boolean {
  return width < WIDTH_CONST.OVERLAY;
}
