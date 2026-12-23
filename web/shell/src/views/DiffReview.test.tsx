import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import type { Diff, Tree } from "../api/types";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

const mainPane = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

const diff: Diff = {
  base: "main",
  head: "fix-502",
  added: 2,
  removed: 1,
  files: [
    {
      path: "relay/forward.py",
      status: "modified",
      added: 1,
      removed: 1,
      hunks: [
        { type: "hunk", text: "@@ -84,3 +90,3 @@ async def forward(req, upstream):" },
        { type: "context", text: "     for attempt in range(3):", old_line: 84, new_line: 90 },
        { type: "remove", text: "-        return await send(timeout=30)", old_line: 85 },
        { type: "add", text: "+        return await send(timeout=cfg.timeout)", new_line: 91 },
      ],
    },
    {
      path: "relay/config.py",
      status: "modified",
      added: 1,
      removed: 0,
      hunks: [
        { type: "hunk", text: "@@ -1,0 +1,1 @@" },
        { type: "add", text: "+timeout = 60", new_line: 1 },
      ],
    },
  ],
} as Diff;

/** The fix-502 row with the given sessions (newest first). */
function withSessions(r: ReturnType<typeof renderApp>, sessions: Array<{ id: string; title: string; status: string }>) {
  const base = r.world.db.tree as Tree;
  const projects = structuredClone(base.projects);
  const row = projects.find((p) => p.project.id === "relaydesk")!.branches.find((b) => b.name === "fix-502")!;
  const template = row.session!;
  row.sessions = sessions.map((s) => ({ ...template, ...s }) as typeof template);
  row.session = row.sessions[0] ?? null;
  return { ...base, projects };
}

function capturePosts(r: ReturnType<typeof renderApp>) {
  const posted: Array<{ sessionId: string; text: string }> = [];
  r.server.events.on("request:start", ({ request }) => {
    const m = /\/api\/sessions\/([^/]+)\/messages$/.exec(new URL(request.url).pathname);
    if (request.method === "POST" && m) {
      void request
        .clone()
        .json()
        .then((b) => posted.push({ sessionId: m[1]!, text: (b as { text: string }).text }));
    }
  });
  return posted;
}

async function openDiff(tree?: (r: ReturnType<typeof renderApp>) => Tree) {
  const r = renderApp("#/wd/relaydesk/fix-502", { width: 1440 });
  cleanup = r.cleanup;
  r.server.use(http.get("*/api/projects/:projectId/branches/:branchName/diff", () => HttpResponse.json(diff)));
  if (tree) {
    const t = tree(r);
    r.server.use(http.get("*/api/tree", () => HttpResponse.json(t)));
    await r.client.invalidateQueries({ queryKey: ["tree"] });
  }
  await r.client.invalidateQueries();
  await waitFor(() => expect(mainPane().querySelector(".changes")).not.toBeNull());
  // Only the first file starts unfolded.
  fireEvent.click(await within(mainPane()).findByRole("button", { name: "全部展开" }));
  return r;
}

const lineButton = (label: string) => within(mainPane()).getByRole("button", { name: label });

async function comment(label: string, text: string) {
  fireEvent.click(await waitFor(() => lineButton(label)));
  const box = await within(mainPane()).findByRole("textbox", { name: /的意见$/ });
  fireEvent.change(box, { target: { value: text } });
  fireEvent.click(within(mainPane()).getByRole("button", { name: "添加" }));
}

describe("diff review handoff", () => {
  test("added, removed and context lines name their side and line number", async () => {
    const r = await openDiff();
    const posted = capturePosts(r);
    await comment("给 relay/forward.py 第 90 行留意见", "上下文行");
    await comment("给 relay/forward.py 第 85 行留意见", "删掉的行");
    await comment("给 relay/forward.py 第 91 行留意见", "新加的行");
    await comment("给 relay/config.py 第 1 行留意见", "另一个文件");

    fireEvent.click(within(mainPane()).getByRole("button", { name: "发送 4 条意见" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    const text = posted[0]!.text;
    expect(posted[0]!.sessionId).toBe("w502");
    expect(text).toContain("`relay/forward.py:90`（新行）");
    expect(text).toContain("> for attempt in range(3):");
    expect(text).toContain("`relay/forward.py:85`（旧行）");
    expect(text).toContain("> -        return await send(timeout=30)");
    expect(text).toContain("`relay/forward.py:91`（新行）");
    expect(text).toContain("`relay/config.py:1`（新行）");
    // One message for every comment; the list clears after success.
    await waitFor(() => expect(within(mainPane()).queryByRole("button", { name: /发送 .* 条意见/ })).toBeNull());
    expect(posted).toHaveLength(1);
  });

  test("a comment typed but not yet added goes out with the rest", async () => {
    const r = await openDiff();
    const posted = capturePosts(r);
    await comment("给 relay/forward.py 第 91 行留意见", "加进去的");
    fireEvent.click(lineButton("给 relay/config.py 第 1 行留意见"));
    const box = await within(mainPane()).findByRole("textbox", { name: /的意见$/ });
    fireEvent.change(box, { target: { value: "还在框里的" } });

    fireEvent.click(within(mainPane()).getByRole("button", { name: "发送 2 条意见" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]!.text).toContain("加进去的");
    expect(posted[0]!.text).toContain("`relay/config.py:1`（新行）");
    expect(posted[0]!.text).toContain("还在框里的");
  });

  test("a failed send keeps every comment and a retry sends them all", async () => {
    const r = await openDiff();
    const posted = capturePosts(r);
    let fail = true;
    r.server.use(
      http.post("*/api/sessions/:sessionId/messages", () =>
        fail ? HttpResponse.json({ error: { code: "internal", message: "boom" } }, { status: 500 }) : undefined,
      ),
    );
    await comment("给 relay/forward.py 第 91 行留意见", "第一条");
    await comment("给 relay/config.py 第 1 行留意见", "第二条");

    fireEvent.click(within(mainPane()).getByRole("button", { name: "发送 2 条意见" }));
    expect(await within(mainPane()).findByText("发送失败，意见都还在，请重试。")).toBeInTheDocument();
    expect(within(mainPane()).getByText("第一条")).toBeInTheDocument();
    expect(within(mainPane()).getByText("第二条")).toBeInTheDocument();

    fail = false;
    fireEvent.click(within(mainPane()).getByRole("button", { name: "发送 2 条意见" }));
    await waitFor(() => expect(posted).toHaveLength(2));
    expect(posted[1]!.text).toContain("第一条");
    expect(posted[1]!.text).toContain("第二条");
    await waitFor(() => expect(within(mainPane()).queryByText("第一条")).toBeNull());
  });

  test("the chosen recipient stays put; if it leaves the list, sending waits for a new pick", async () => {
    const two = [
      { id: "w-new", title: "新会话", status: "running" },
      { id: "w-old", title: "旧会话", status: "done" },
    ];
    const r = await openDiff((r) => withSessions(r, two));
    const posted = capturePosts(r);
    await comment("给 relay/config.py 第 1 行留意见", "看看这里");
    const picker = within(mainPane()).getByRole("combobox", { name: "发给哪个对话" });
    expect(picker).toHaveValue("w-new");
    fireEvent.change(picker, { target: { value: "w-old" } });

    // A newer run appears: the choice does not move.
    const three = [{ id: "w-newest", title: "最新会话", status: "running" }, ...two];
    const t3 = withSessions(r, three);
    r.server.use(http.get("*/api/tree", () => HttpResponse.json(t3)));
    await r.client.invalidateQueries({ queryKey: ["tree"] });
    await waitFor(() => expect(within(picker).getByText("最新会话")).toBeInTheDocument());
    expect(picker).toHaveValue("w-old");

    // The chosen run drops out of the list: sending is blocked, not redirected.
    const t1 = withSessions(r, [three[0]!, three[1]!]);
    r.server.use(http.get("*/api/tree", () => HttpResponse.json(t1)));
    await r.client.invalidateQueries({ queryKey: ["tree"] });
    expect(await within(mainPane()).findByText(/请重新选择发给谁/)).toBeInTheDocument();
    const sendBtn = within(mainPane()).getByRole("button", { name: "发送 1 条意见" });
    expect(sendBtn).toBeDisabled();
    fireEvent.click(sendBtn);
    expect(posted).toHaveLength(0);

    fireEvent.change(within(mainPane()).getByRole("combobox", { name: "发给哪个对话" }), {
      target: { value: "w-new" },
    });
    fireEvent.click(within(mainPane()).getByRole("button", { name: "发送 1 条意见" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]!.sessionId).toBe("w-new");
  });

  test("a workspace with no session shows no line-comment action", async () => {
    await openDiff((r) => withSessions(r, []));
    await waitFor(() => expect(within(mainPane()).getByText("relay/config.py")).toBeInTheDocument());
    expect(mainPane().querySelector(".ln.pickable")).toBeNull();
    expect(screen.queryByRole("button", { name: /留意见$/ })).toBeNull();
  });
});
