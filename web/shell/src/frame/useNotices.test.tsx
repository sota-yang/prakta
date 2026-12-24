import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Ask } from "../api/types";
import { renderApp } from "../test/renderApp";
import { left } from "../test/user";

const told: string[] = [];
let cleanup: (() => void) | undefined;
beforeEach(() => {
  told.length = 0;
  vi.stubGlobal(
    "Notification",
    class {
      static permission = "granted";
      constructor(title: string) {
        told.push(title);
      }
    },
  );
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
});
afterEach(() => {
  cleanup?.();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("a question that comes at night, where the owner is, is told in the morning", async () => {
  const clocks = vi.spyOn(window, "setInterval");
  const r = await renderApp("#/plugins", {
    prepare: (world) => void world.change("/api/settings/general", { timezone: "Asia/Shanghai", quiet_hours: { on: true, from: "23:00", to: "08:00" } }),
  });
  cleanup = r.cleanup;
  const minute = () => clocks.mock.calls.find(([, every]) => every === 60_000)?.[0] as (() => void) | undefined;
  await waitFor(() => expect(minute()).toBeDefined());
  await screen.findByTitle(/^待确认 \d/);
  await left().findByRole("button", { name: /^做一页一周请求量/ });
  const [ask] = r.world.get<{ items: Ask[] }>("/api/asks").items;
  const at = (time: string, run: () => void) => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(time) });
    return act(async () => {
      run();
      await new Promise((done) => setTimeout(done, 20));
    });
  };

  await at("2026-01-01T18:00:00Z", () => {
    r.world.emit("asks", "upsert", { ...ask!, id: "urgent", title: "等不了", urgent: true });
    r.world.emit("asks", "upsert", { ...ask!, id: "later", title: "不急", urgent: false });
  });
  expect(told).toEqual(["等不了"]);
  await at("2026-01-01T23:59:00Z", minute()!);
  expect(told).toEqual(["等不了"]);
  await at("2026-01-02T00:00:00Z", minute()!);
  expect(told).toEqual(["等不了", "不急"]);
  await at("2026-01-02T00:01:00Z", minute()!);
  expect(told).toHaveLength(2);
});
