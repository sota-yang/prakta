import { describe, expect, test } from "vitest";
import { DRAG_MIME, tabDrag } from "./tabDrag";

describe("tabDrag", () => {
  test("keeps the payload across handlers and exposes it through dataTransfer", () => {
    const store: Record<string, string> = {};
    const transfer = {
      setData: (type: string, value: string) => {
        store[type] = value;
      },
      getData: (type: string) => store[type] ?? "",
      effectAllowed: "",
      dropEffect: "",
    } as unknown as DataTransfer;
    const payload = { from: "pane" as const, target: { kind: "wt" as const, sessionId: "w1" }, tab: "changes" };
    tabDrag.start(payload, { dataTransfer: transfer });
    expect(store[DRAG_MIME]).toContain("w1");
    expect(tabDrag.get({ dataTransfer: transfer })).toEqual(payload);
    tabDrag.end();
    expect(tabDrag.get()).toBeNull();
  });

  test("ignores missing or malformed dataTransfer payloads", () => {
    tabDrag.end();
    expect(tabDrag.get()).toBeNull();
    const bad = { getData: () => "not json" } as unknown as DataTransfer;
    expect(tabDrag.get({ dataTransfer: bad })).toBeNull();
  });
});
