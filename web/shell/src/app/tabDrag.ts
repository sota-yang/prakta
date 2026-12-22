/** In-flight tab drag payload. A module-level holder keeps the drag working
 * across re-renders and in tests (where DataTransfer is absent); the HTML5
 * dataTransfer copy keeps it working when React's handler is bypassed. */
export type TabDrag =
  | { from: "pane"; target: { kind: "wt"; sessionId: string } | { kind: "agent"; agentId: string }; tab: string }
  | { from: "centre"; key: string };

export const DRAG_MIME = "application/x-prakta-tab";

let current: TabDrag | null = null;

export const tabDrag = {
  start(payload: TabDrag, e?: { dataTransfer?: DataTransfer | null }) {
    current = payload;
    if (e?.dataTransfer) {
      e.dataTransfer.effectAllowed = "move";
      try {
        e.dataTransfer.setData(DRAG_MIME, JSON.stringify(payload));
      } catch {
        // jsdom's DataTransfer stub has no data store
      }
    }
  },
  get(e?: { dataTransfer?: DataTransfer | null }): TabDrag | null {
    if (current) return current;
    try {
      const raw = e?.dataTransfer?.getData(DRAG_MIME);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as TabDrag;
      return parsed && typeof parsed === "object" && "from" in parsed ? parsed : null;
    } catch {
      return null;
    }
  },
  end() {
    current = null;
  },
};
