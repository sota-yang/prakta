import { act, fireEvent, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { qk } from "../api/liveCache";
import type { Session } from "../api/types";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;
const MERGE = "*/api/projects/:projectId/branches/:branchName/merge";

async function open(hash: string) {
  const r = renderApp(hash);
  cleanup = r.cleanup;
  await waitFor(() => expect(main().querySelector(".chead")).not.toBeNull());
  return r;
}

/** The demo's w502 still waits on fix-502; mark it done so the branch is free to merge. */
function finishW502(r: ReturnType<typeof renderApp>) {
  act(() => {
    r.client.setQueryData<{ items: Session[] }>(qk.sessions, (d) =>
      d ? { items: d.items.map((s) => (s.id === "w502" ? { ...s, status: "done" } : s)) } : d,
    );
  });
}

/** r502 with the branch free, 合并 showing. */
async function openFree() {
  const r = await open("#/s/r502");
  await waitFor(() => expect(r.client.getQueryData(qk.sessions)).toBeDefined());
  finishW502(r);
  await within(main()).findByRole("button", { name: /^合并$/ });
  return r;
}

/** Clicks 合并 and the confirming second click. */
async function merge() {
  fireEvent.click(await within(main()).findByRole("button", { name: /^合并$/ }));
  fireEvent.click(await within(main()).findByRole("button", { name: "确认合并到 main" }));
  return within(main()).findByRole("status");
}

describe("合并 in a worker session", () => {
  test("shows on a finished session whose branch has changes, not on running or terminal ones", async () => {
    const r = await open("#/s/r502");
    // w502 still waits on fix-502: no merge until it is done.
    expect(within(main()).queryByRole("button", { name: /^合并$/ })).toBeNull();
    finishW502(r);
    expect(await within(main()).findByRole("button", { name: /^合并$/ })).toBeInTheDocument();
    cleanup?.();
    await open("#/s/wnoeta");
    expect(within(main()).queryByRole("button", { name: /^合并$/ })).toBeNull();
    cleanup?.();
    await open("#/s/tterm");
    expect(within(main()).queryByRole("button", { name: /^合并$/ })).toBeNull();
    // The owner's own terminal session is view-only, with no control that cannot act.
    expect(document.querySelector(".box.ro")?.textContent).toContain("此处只读");
    expect(document.querySelector(".box.ro button")).toBeNull();
  });

  test("a merge that goes in takes the branch out of the tree", async () => {
    const r = await openFree();
    let asked = "";
    r.server.use(
      http.post(MERGE, ({ params }) => {
        asked = `${String(params.projectId)}/${String(params.branchName)}`;
        r.world.db.removeBranch("relaydesk", "fix-502");
        return HttpResponse.json({
          merged: true,
          commit: "abc1234def",
          conflicts: [],
          via: "local",
          branch: { id: "relaydesk/fix-502", project_id: "relaydesk", name: "fix-502", listed_as: "live" },
          deploy: null,
        });
      }),
    );
    const branchRows = () => [...document.querySelectorAll("#side .br")].filter((e) => e.textContent === "fix-502");
    expect(branchRows()).toHaveLength(1);
    const notice = await merge();
    expect(asked).toBe("relaydesk/fix-502");
    expect(notice.textContent).toContain("已合并到 main");
    await waitFor(() => expect(branchRows()).toHaveLength(0));
    expect(within(main()).queryByRole("button", { name: /^合并$/ })).toBeNull();
  });

  test("conflicts list their files and leave the branch", async () => {
    const r = await openFree();
    r.server.use(
      http.post(MERGE, () =>
        HttpResponse.json({
          merged: false,
          conflicts: ["relay/retry.py", "tests/test_retry.py"],
          via: "local",
          branch: { id: "relaydesk/fix-502", project_id: "relaydesk", name: "fix-502", listed_as: "live" },
          commit: null,
          deploy: null,
        }),
      ),
    );
    const notice = await merge();
    expect(notice.textContent).toContain("有冲突，未合并");
    expect(notice.textContent).toContain("relay/retry.py");
    expect(notice.textContent).toContain("tests/test_retry.py");
    expect(within(main()).getByRole("button", { name: /^合并$/ })).toBeInTheDocument();
  });

  test("uncommitted changes are listed per side", async () => {
    const r = await openFree();
    r.server.use(
      http.post(MERGE, () =>
        HttpResponse.json(
          { error: { code: "dirty", message: "dirty", details: [{ main: ["README.md"], branch: ["relay/x.py"] }] } },
          { status: 409 },
        ),
      ),
    );
    const notice = await merge();
    expect(notice.textContent).toContain("有未提交的改动");
    expect(notice.textContent).toContain("分支目录");
    expect(notice.textContent).toContain("relay/x.py");
    expect(notice.textContent).toContain("你的主目录");
    expect(notice.textContent).toContain("README.md");
  });

  test("busy (a worker started meanwhile) names it; offline says so", async () => {
    const r = await openFree();
    // The server still sees w502 waiting there: it refuses.
    const busy = await merge();
    expect(busy.textContent).toContain("还在 fix-502 上干活");
    expect(within(busy).getByRole("button", { name: "查看" })).toBeInTheDocument();
    r.server.use(
      http.post(MERGE, () =>
        HttpResponse.json({ error: { code: "machine_offline", message: "machine dev is offline" } }, { status: 503 }),
      ),
    );
    const offline = await merge();
    await waitFor(() => expect(offline.textContent).toContain("Daemon 未连接"));
  });
});
