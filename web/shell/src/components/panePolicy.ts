// Pure width-threshold policy from the prototype (inventory §1.8):
// 820 mobile, 1100 split-as-pane, 1180 auto right pane, 1560 split+pane.
export const WIDTH_CONST = {
  MOBILE: 820,
  SPLIT: 1100,
  PANE: 1180,
  SPLIT_PANE: 1560,
} as const;

/** Split opens inline only at >= 1100; below it the session opens as a tab. */
export function splitAllowed(width: number): boolean {
  return width >= WIDTH_CONST.SPLIT;
}

/** Split and right pane coexist only at >= 1560. */
export function paneCoexistsWithSplit(width: number): boolean {
  return width >= WIDTH_CONST.SPLIT_PANE;
}

/**
 * Whether navigating to a session should auto-open the right pane
 * (prototype `openTab` L1430-1443). Explicit contexts always open and are
 * handled by the caller; this covers implicit navigation.
 */
export function shouldAutoOpenPane(args: {
  isWorker: boolean;
  width: number;
  noAuto: boolean;
  sticky: boolean;
}): boolean {
  const { isWorker, width, noAuto, sticky } = args;
  if (width < WIDTH_CONST.PANE) return false;
  if (isWorker) return !noAuto;
  return sticky;
}
