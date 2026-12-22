import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import { EditorView } from "@codemirror/view";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
  vi.restoreAllMocks();
});

const pane = () => document.getElementById("rp")!;
const tabNames = () => [...pane().querySelectorAll(".rtab")].map((t) => t.textContent);

async function openPane(hash: string) {
  const r = renderApp(hash, { width: 1440 });
  cleanup = r.cleanup;
  await waitFor(() => expect(pane().querySelector(".rtabs")).not.toBeNull());
  return r;
}

describe("right-pane tabs come from the session's plugin panels", () => {
  test("a branch shows its panels, then the terminal and the browser", async () => {
    const r = await openPane("#/s/w502?pane=notes");
    r.server.use(
      http.get("*/api/sessions/w502/panels", () =>
        HttpResponse.json({
          items: [
            { id: "notes", title: "说明", icon: "doc", plugin_id: "x" },
            { id: "count", title: "计数", icon: null, plugin_id: "x" },
          ],
        }),
      ),
      http.get("*/api/sessions/w502/panels/notes", () =>
        HttpResponse.json({ id: "notes", title: "说明", data: { type: "markdown", text: "## 先看这里" } }),
      ),
      http.get("*/api/sessions/w502/panels/count", () =>
        HttpResponse.json({ id: "count", title: "计数", data: { type: "number", value: 42, label: "个测试" } }),
      ),
    );
    await r.client.invalidateQueries({ queryKey: ["panels"] });
    await waitFor(() =>
      expect(tabNames()).toEqual(["改动", "文件", "说明", "计数", "终端", "浏览器"]),
    );
    expect(await within(pane()).findByRole("heading", { name: "先看这里" })).toBeInTheDocument();
    fireEvent.click(within(pane()).getByRole("button", { name: "计数" }));
    expect(await within(pane()).findByText("42")).toBeInTheDocument();
    expect(within(pane()).getByText("个测试")).toBeInTheDocument();
  });

  test("the demo's branch panels: changes first, terminal and browser, then the PR", async () => {
    await openPane("#/s/w502");
    await waitFor(() => expect(tabNames()).toEqual(["改动", "文件", "终端", "浏览器", "PR"]));
    expect(await within(pane()).findByText("relay/forward.py")).toBeInTheDocument();
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    fireEvent.click(within(pane()).getByRole("button", { name: "PR" }));
    expect(await within(pane()).findByRole("heading", { name: "#41 转发层重试改成退避" })).toBeInTheDocument();
    fireEvent.click(within(pane()).getByText("状态").closest(".chk")!);
    expect(opened).toHaveBeenCalledWith("https://prakta.example/relaydesk/pull/41", "_blank", "noopener,noreferrer");
  });

  test("a branch without a PR hides the PR tab", async () => {
    await openPane("#/s/wrewrite?pane=diff");
    await waitFor(() => expect(tabNames()).toEqual(["改动", "文件", "终端", "浏览器"]));
  });

  test("with no plugin panels a branch opens on the native changes tab, never the terminal unasked", async () => {
    const r = renderApp("#/s/w502?pane=diff", { width: 1440 });
    cleanup = r.cleanup;
    r.server.use(http.get("*/api/sessions/w502/panels", () => HttpResponse.json({ items: [] })));
    await waitFor(() => expect(pane().querySelector(".rtab.on")).toHaveTextContent("改动"));
    expect(tabNames()).toEqual(["改动", "文件", "终端", "浏览器"]);
    expect(pane().querySelector(".bterm")).toBeNull();
  });

  test("an agent's pane is its files, with 编辑 in the header", async () => {
    await openPane("#/s/dm-cs?pane=afiles");
    await waitFor(() => expect(tabNames()).toEqual(["文件"]));
    expect(await within(pane()).findByText("SOUL.md")).toBeInTheDocument();
    fireEvent.click(within(pane()).getByRole("button", { name: "编辑" }));
    await waitFor(() => expect(window.location.hash).toBe("#/editbot/cs"));
  });

  test("a skill file in an agent's 文件 opens under the server's skill id and saves there", async () => {
    const r = await openPane("#/s/dm-cs?pane=afiles");
    // The server's shapes: the agent's tree lists the skill's files; skill ids are `<agent>:<skill>`.
    const skillFile = "agents/cs/skills/cso/scripts/usage.py";
    const puts: string[] = [];
    r.server.use(
      http.get("*/api/agents/cs/files", () =>
        HttpResponse.json({
          tree: [
            { name: "skills", path: "agents/cs/skills", type: "dir", children: [
              { name: "cso", path: "agents/cs/skills/cso", type: "dir", children: [
                { name: "SKILL.md", path: "agents/cs/skills/cso/SKILL.md", type: "file" },
                { name: "scripts", path: "agents/cs/skills/cso/scripts", type: "dir", children: [
                  { name: "usage.py", path: skillFile, type: "file" },
                ] },
              ] },
            ] },
          ],
          files: [],
        }),
      ),
      http.get("*/api/skills", () =>
        HttpResponse.json({
          items: [
            {
              id: "cs:cso", name: "cso", description: null, dir: "agents/cs/skills/cso", scope: "agent",
              scope_label: "relaydesk 客服", owner_agent_id: "cs", read_only: false,
              files: [{ path: "SKILL.md" }, { path: "scripts/usage.py" }],
            },
          ],
          tree: [],
        }),
      ),
      http.get("*/api/skills/:skillId/files/*", ({ params }) =>
        params.skillId === "cs:cso"
          ? HttpResponse.json({ path: "scripts/usage.py", content: "print('用量')\n", size: 15, editable: true })
          : HttpResponse.json({ error: { code: "not_found", message: "no skill" } }, { status: 404 }),
      ),
      http.put("*/api/skills/:skillId/files/*", async ({ params, request }) => {
        puts.push(`${String(params.skillId)} ${decodeURIComponent(new URL(request.url).pathname.split("/files/")[1]!)}`);
        const body = (await request.json()) as { content: string };
        return HttpResponse.json({ path: "scripts/usage.py", content: body.content, size: body.content.length, editable: true });
      }),
    );
    await r.client.invalidateQueries({ queryKey: ["agentFiles"] });
    fireEvent.click(await within(pane()).findByText("usage.py"));
    await waitFor(() => expect(window.location.hash).toBe("#/skill/cs:cso/scripts/usage.py"));
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await waitFor(() => expect(main.querySelector(".skf .dh")?.textContent).toContain(skillFile));
    expect(await within(main).findByText(/用量/)).toBeInTheDocument();
    const view = EditorView.findFromDOM(main.querySelector<HTMLElement>(".skf .cm-editor")!)!;
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: "print('用量 2')\n" } });
    fireEvent.click(await within(main).findByRole("button", { name: "保存" }));
    await waitFor(() => expect(puts).toEqual(["cs:cso scripts/usage.py"]));
  });
});

describe("the file tree", () => {
  test("folders with changes start open; any folder folds and unfolds", async () => {
    await openPane("#/s/w502?pane=files");
    const tree = await waitFor(() => {
      const el = pane().querySelector<HTMLElement>(".ptree");
      expect(el).not.toBeNull();
      return el!;
    });
    const relay = within(tree).getByText("relay").closest(".n")!;
    const tests = within(tree).getByText("tests").closest(".n")!;
    const web = within(tree).getByText("web").closest(".n")!;
    expect(relay).toHaveAttribute("aria-expanded", "true");
    expect(within(tree).getByText("forward.py")).toBeInTheDocument();
    expect(within(tree).getByText("forward.py").closest(".n")!.querySelector(".mk")).toHaveTextContent("M");
    expect(tests).toHaveAttribute("aria-expanded", "true");
    expect(within(tree).getByText("test_forward_retry.py").closest(".n")!.querySelector(".mk")).toHaveTextContent("A");
    expect(web).toHaveAttribute("aria-expanded", "false");
    expect(within(tree).queryByText("main.tsx")).toBeNull();

    fireEvent.click(relay);
    expect(within(tree).queryByText("forward.py")).toBeNull();
    fireEvent.click(web);
    expect(within(tree).getByText("main.tsx")).toBeInTheDocument();
    fireEvent.click(relay);
    expect(within(tree).getByText("forward.py")).toBeInTheDocument();
  });

  test("a file opens in the middle", async () => {
    await openPane("#/s/w502?pane=files");
    fireEvent.click(await within(pane()).findByText("forward.py"));
    await waitFor(() => expect(window.location.hash).toBe("#/wf/relaydesk/fix-502/relay/forward.py"));
  });
});

describe("changes and files open in the middle", () => {
  const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

  test("a changed file opens that file's diff; the link below opens them all", async () => {
    await openPane("#/s/w502");
    fireEvent.click(await within(pane()).findByText("relay/config.py"));
    await waitFor(() => expect(window.location.hash).toBe("#/wd/relaydesk/fix-502/relay/config.py"));
    await waitFor(() => expect(main().querySelectorAll(".diff")).toHaveLength(1));
    expect(main().querySelector(".diff .fh2")).toHaveTextContent("relay/config.py");
    expect(document.getElementById("tabs")).toHaveTextContent("config.py 的改动");

    fireEvent.click(within(main()).getByRole("button", { name: "全部改动" }));
    await waitFor(() => expect(window.location.hash).toBe("#/wd/relaydesk/fix-502"));
    await waitFor(() => expect(main().querySelectorAll(".diff").length).toBeGreaterThan(1));
  });

  test("editing a worktree file in CodeMirror and 存下 writes it back with the sha", async () => {
    const r = renderApp("#/file/w502/relay/forward.py", { width: 1440 });
    cleanup = r.cleanup;
    const put = vi.fn();
    r.server.use(
      http.put("*/api/projects/:p/branches/:b/files/*", async ({ params, request }) => {
        const body = (await request.json()) as { content: string; base_sha?: string | null };
        put(params.p, params.b, decodeURIComponent(new URL(request.url).pathname), body);
        return HttpResponse.json({
          path: "relay/forward.py",
          content: body.content,
          sha256: "newsha",
          lines: [{ n: 1, text: body.content }],
        });
      }),
    );
    const cm = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('[data-pane="main"] .cm-editor');
      if (!el) throw new Error("cm not ready");
      const view = EditorView.findFromDOM(el);
      if (!view) throw new Error("cm view missing");
      return view;
    });
    expect(cm.state.doc.toString()).toContain("async def forward(req, upstream):");
    cm.dispatch({ changes: { from: 0, to: cm.state.doc.length, insert: "print('saved')" } });
    const save = await within(main()).findByRole("button", { name: "保存" });
    fireEvent.click(save);
    await waitFor(() => expect(put).toHaveBeenCalled());
    const [p, b, url, body] = put.mock.calls[0]!;
    expect([p, b]).toEqual(["relaydesk", "fix-502"]);
    expect(url).toContain("/api/projects/relaydesk/branches/fix-502/files/relay/forward.py");
    expect(body.content).toBe("print('saved')");
    expect(typeof body.base_sha).toBe("string");
    await waitFor(() => expect(within(main()).queryByRole("button", { name: "保存" })).toBeNull());
  });

  test("a stale sha save shows the conflict banner and keeps the draft", async () => {
    const r = renderApp("#/wf/relaydesk/fix-502/relay/forward.py", { width: 1440 });
    cleanup = r.cleanup;
    r.server.use(
      http.put("*/api/projects/:p/branches/:b/files/*", () =>
        HttpResponse.json(
          { error: { code: "conflict", message: "changed", details: [{ sha: "disksha" }] } },
          { status: 409 },
        ),
      ),
    );
    const cm = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('[data-pane="main"] .cm-editor');
      const view = el ? EditorView.findFromDOM(el) : null;
      if (!view) throw new Error("cm not ready");
      return view;
    });
    cm.dispatch({ changes: { from: 0, to: cm.state.doc.length, insert: "conflicted edit" } });
    fireEvent.click(await within(main()).findByRole("button", { name: "保存" }));
    const alert = await within(main()).findByRole("alert");
    expect(alert.textContent).toContain("另一个 Agent");
    expect(within(alert).getByRole("button", { name: "仍要覆盖" })).toBeInTheDocument();
    expect(cm.state.doc.toString()).toBe("conflicted edit");
  });

  test("a refused save keeps the draft and says why", async () => {
    const r = renderApp("#/wf/relaydesk/fix-502/relay/forward.py", { width: 1440 });
    cleanup = r.cleanup;
    r.server.use(
      http.put("*/api/projects/:p/branches/:b/files/*", () =>
        HttpResponse.json({ error: { code: "invalid", message: "relay/forward.py leads outside the worktree" } }, { status: 422 }),
      ),
    );
    const cm = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('[data-pane="main"] .cm-editor');
      const view = el ? EditorView.findFromDOM(el) : null;
      if (!view) throw new Error("cm not ready");
      return view;
    });
    cm.dispatch({ changes: { from: 0, to: cm.state.doc.length, insert: "x" } });
    fireEvent.click(await within(main()).findByRole("button", { name: "保存" }));
    expect(await within(main()).findByRole("alert")).toHaveTextContent("leads outside the worktree");
    expect(cm.state.doc.toString()).toBe("x");
  });

  test("a file draft survives switching to another centre tab and back", async () => {
    const r = renderApp("#/wf/relaydesk/fix-502/relay/forward.py", { width: 1440 });
    cleanup = r.cleanup;
    const cm = await waitFor(() => {
      const view = EditorView.findFromDOM(document.querySelector<HTMLElement>('[data-pane="main"] .cm-editor')!);
      if (!view) throw new Error("cm not ready");
      return view;
    });
    cm.dispatch({ changes: { from: 0, to: cm.state.doc.length, insert: "PERSISTED DRAFT" } });
    await within(main()).findByRole("button", { name: "保存" });

    fireEvent.click(await screen.findByRole("tab", { name: /总览/ }));
    await waitFor(() => expect(main().textContent).toContain("待处理"));

    fireEvent.click(await screen.findByRole("tab", { name: /forward\.py/ }));
    const cm2 = await waitFor(() => {
      const view = EditorView.findFromDOM(document.querySelector<HTMLElement>('[data-pane="main"] .cm-editor')!);
      if (!view) throw new Error("cm not ready");
      return view;
    });
    expect(cm2.state.doc.toString()).toBe("PERSISTED DRAFT");
    expect(within(main()).getByRole("button", { name: "保存" })).toBeInTheDocument();
  });

  test("a refetch that moves the sha under a dirty buffer warns and keeps the old base", async () => {
    const r = renderApp("#/wf/relaydesk/fix-502/relay/forward.py", { width: 1440 });
    cleanup = r.cleanup;
    let sha = "sha-A";
    const puts: Array<Record<string, unknown>> = [];
    r.server.use(
      http.get("*/api/projects/:p/branches/:b/files/*", () =>
        HttpResponse.json({
          path: "relay/forward.py",
          content: "original\n",
          sha256: sha,
          language: "python",
          lines: [{ n: 1, text: "original", changed: false }],
          changed_lines: [],
        }),
      ),
      http.put("*/api/projects/:p/branches/:b/files/*", async ({ request }) => {
        puts.push((await request.json()) as Record<string, unknown>);
        return HttpResponse.json(
          { error: { code: "conflict", message: "changed", details: [{ sha: "sha-B" }] } },
          { status: 409 },
        );
      }),
    );
    // Settle the stable base sha through the overriding GET handler.
    await r.client.invalidateQueries({ queryKey: ["branchFile", "relaydesk", "fix-502", "relay/forward.py"] });
    const cm = await waitFor(() => {
      const view = EditorView.findFromDOM(document.querySelector<HTMLElement>('[data-pane="main"] .cm-editor')!);
      if (!view) throw new Error("cm not ready");
      return view;
    });
    cm.dispatch({ changes: { from: 0, to: cm.state.doc.length, insert: "dirty edit" } });

    // Another session advances the file on disk; a focus/refetch pulls sha-B.
    sha = "sha-B";
    await r.client.invalidateQueries({ queryKey: ["branchFile", "relaydesk", "fix-502", "relay/forward.py"] });
    const alert = await within(main()).findByRole("alert");
    expect(alert).toHaveTextContent("另一个 Agent");

    // The non-force save must still carry the draft's original base (sha-A).
    fireEvent.click(within(main()).getByRole("button", { name: "保存" }));
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]!.base_sha).toBe("sha-A");
  });
});

describe("the browser tab", () => {
  test("frames the dev server's page; reload refetches it, the arrow opens it in a new tab", async () => {
    await openPane("#/s/w502?pane=browser");
    const frame = await waitFor(() => {
      const el = pane().querySelector("iframe");
      expect(el).not.toBeNull();
      return el!;
    });
    expect(frame).toHaveAttribute("src", "http://localhost:5173/quota");
    expect(within(pane()).queryByLabelText("后退")).toBeNull();
    fireEvent.click(within(pane()).getByLabelText("重新加载"));
    expect(pane().querySelector("iframe")).not.toBe(frame);
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    fireEvent.click(within(pane()).getByLabelText("在新标签页打开"));
    expect(opened).toHaveBeenCalledWith("http://localhost:5173/quota", "_blank", "noopener,noreferrer");
  });

  test("says so when the worker printed no local address", async () => {
    const r = await openPane("#/s/wnoeta?pane=browser");
    r.server.use(
      http.get("*/api/sessions/wnoeta/preview", () => HttpResponse.json({ url: null, title: null, status: "unknown" })),
    );
    await r.client.invalidateQueries({ queryKey: ["preview"] });
    expect(await within(pane()).findByText(/暂无可预览的网页/)).toBeInTheDocument();
    expect(pane().querySelector("iframe")).toBeNull();
  });
});

describe("dragging tabs between the centre and the right pane", () => {
  const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;
  const app = () => document.getElementById("app")!;

  test("a right-pane tab dropped on the centre opens as a centre tab", async () => {
    await openPane("#/s/w502");
    await waitFor(() => expect(pane().querySelector(".rtab.on")).toHaveTextContent("改动"));
    const tab = [...pane().querySelectorAll<HTMLElement>(".rtab")].find((t) => t.textContent === "改动")!;
    fireEvent.dragStart(tab);
    const work = document.querySelector<HTMLElement>(".work")!;
    expect(app().className).toContain("tab-drag");
    fireEvent.dragOver(work);
    fireEvent.drop(work);
    // `diff:<sid>` canonicalizes to the workspace `wd:` key via the redirect.
    await waitFor(() => expect(window.location.hash).toBe("#/wd/relaydesk/fix-502"));
    await waitFor(() => expect(main().querySelector(".diff .fh2")).toHaveTextContent("relay/forward.py"));
    expect(app().className).not.toContain("tab-drag");
  });

  test("a centre tab dropped on the right pane is parked there as a tab", async () => {
    await openPane("#/s/w502");
    const centreTab = [...tabs().querySelectorAll<HTMLElement>(".tab")].find((t) => t.textContent?.includes("work-07dd") || t.textContent?.includes("fix-502"))!;
    fireEvent.dragStart(centreTab);
    fireEvent.dragOver(pane());
    fireEvent.drop(pane());
    await waitFor(() => expect(tabNames().some((n) => n?.includes("fix-502") || n?.includes("work-07dd"))).toBe(true));
    const parked = [...pane().querySelectorAll<HTMLElement>(".rtab")].find((t) => t.textContent?.includes("fix-502") || t.textContent?.includes("work-07dd"))!;
    fireEvent.click(parked);
    expect(main().querySelector(".chead")).not.toBeNull();
    // Closing the parked tab removes it from the strip.
    const close = parked.querySelector(".x")!;
    fireEvent.click(close);
    await waitFor(() => expect(tabNames().some((n) => n?.includes("fix-502") && n !== "fix-502")).toBe(false));
  });
});

const tabs = () => document.getElementById("tabs")!;

describe("sidebar and right-pane widths", () => {
  test("the sidebar splitter drags a new width and remembers it", async () => {
    localStorage.removeItem("prakta-sw");
    window.localStorage.removeItem("prakta-sw");
    const r = renderApp("#/s/w502", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(document.querySelector(".side-split")).not.toBeNull());
    const app = document.getElementById("app")!;
    expect(app.style.getPropertyValue("--sw")).toBe("272px");
    const split = document.querySelector<HTMLElement>(".side-split")!;
    fireEvent.pointerDown(split, { clientX: 272 });
    fireEvent.pointerMove(window, { clientX: 332 });
    fireEvent.pointerUp(window);
    expect(app.style.getPropertyValue("--sw")).toBe("332px");
    expect(localStorage.getItem("prakta-sw")).toBe("332");
  });

  test("the right-pane splitter drags its width within bounds", async () => {
    localStorage.removeItem("prakta-rw");
    const r = renderApp("#/s/w502", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(document.querySelector(".rp-split")).not.toBeNull());
    const app = document.getElementById("app")!;
    expect(app.style.getPropertyValue("--rw")).toBe("460px");
    const split = document.querySelector<HTMLElement>(".rp-split")!;
    // Dragging the pane's left edge left widens it; a huge drag stops at the max.
    fireEvent.pointerDown(split, { clientX: 980 });
    fireEvent.pointerMove(window, { clientX: 900 });
    fireEvent.pointerUp(window);
    expect(app.style.getPropertyValue("--rw")).toBe("540px");
    fireEvent.pointerDown(split, { clientX: 900 });
    fireEvent.pointerMove(window, { clientX: -1000 });
    fireEvent.pointerUp(window);
    expect(app.style.getPropertyValue("--rw")).toBe("820px");
  });

  test("a stored width is picked up again on the next load", async () => {
    localStorage.setItem("prakta-sw", "310");
    const r = renderApp("#/", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(document.querySelector(".side-split")).not.toBeNull());
    expect(document.getElementById("app")!.style.getPropertyValue("--sw")).toBe("310px");
  });
});

describe("the composer's context fill", () => {
  const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

  const open = async (hash: string) => {
    const r = renderApp(hash, { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
    return r;
  };

  test("a Bot conversation shows how full its last turn was", async () => {
    await open("#/s/dm-cs");
    expect(await within(main()).findByText("上下文 34%")).toBeInTheDocument();
  });

  test("nothing shows while the window or the prompt size is unknown", async () => {
    const r = await open("#/s/dm-cs");
    await within(main()).findByText("上下文 34%");
    r.server.use(
      http.get("*/api/sessions/:sessionId/context", () =>
        HttpResponse.json({ model: "deepseek-v4.1-flash", input_tokens: 43520, context_window: null }),
      ),
    );
    await r.client.invalidateQueries({ queryKey: ["sessionContext"] });
    await waitFor(() => expect(within(main()).queryByText(/上下文 \d+%/)).toBeNull());
  });
});
