import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { EditorView } from "@codemirror/view";
import { http, HttpResponse } from "msw";
import { qk } from "../api/liveCache";
import type { AgentFile } from "../api/types";
import { renderApp } from "../test/renderApp";
import { soulLooksValid } from "./AgentDocView";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

async function boot(hash: string, ready?: string | RegExp) {
  const r = renderApp(hash);
  cleanup = r.cleanup;
  await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
  if (ready) await screen.findByText(ready);
  return r;
}

const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

/** The centre tab's CodeMirror view, once it has mounted. */
function editor(): Promise<EditorView> {
  return waitFor(() => {
    const el = main().querySelector<HTMLElement>(".cm-editor");
    const view = el ? EditorView.findFromDOM(el) : null;
    if (!view) throw new Error("editor not ready");
    return view;
  });
}

function setText(view: EditorView, text: string) {
  view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } });
}

describe("SOUL.md centre tab", () => {
  test("opens the whole file as source, with the reviewer change card", async () => {
    await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    const doc = (await editor()).state.doc.toString();
    expect(doc.startsWith("---\nname: relaydesk 客服\n")).toBe(true);
    expect(doc).toContain("color: teal");
    expect(doc).toContain("客户报错，先查上游状态和最近 1 小时的错误日志");
    expect(main().querySelector(".cm-content")?.getAttribute("contenteditable")).toBe("true");
  });

  test("预览 renders the front matter and body", async () => {
    await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    await editor();
    fireEvent.click(within(main()).getByRole("button", { name: "预览" }));
    await waitFor(() => expect(main().querySelector(".yaml.front b")?.textContent).toBe("name:"));
    expect(main().querySelector(".cm-editor")).toBeNull();
    fireEvent.click(within(main()).getByRole("button", { name: "源码" }));
    await editor();
  });

  test("invalid SOUL.md shows the validation error and is not saved", async () => {
    const r = await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    const saveSpy = vi.fn();
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT" && request.url.includes("/files/agent")) saveSpy();
    });
    setText(await editor(), "no frontmatter at all\n");
    fireEvent.click(await within(main()).findByRole("button", { name: "保存" }));
    expect(await within(main()).findByRole("alert")).toHaveTextContent("格式错误");
    await waitFor(() => expect(saveSpy).not.toHaveBeenCalled());
  });

  test("a save sends the whole file, frontmatter included", async () => {
    const r = await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    let sent: string | null = null;
    r.server.events.on("request:start", async ({ request }) => {
      if (request.method === "PUT" && request.url.includes("/files/agent")) {
        sent = ((await request.clone().json()) as { content: string }).content;
      }
    });
    const view = await editor();
    setText(view, view.state.doc.toString().replace("color: teal", "color: pink"));
    fireEvent.click(await within(main()).findByRole("button", { name: "保存" }));
    expect(await screen.findByText("已保存")).toBeInTheDocument();
    expect(sent!.startsWith("---\nname: relaydesk 客服")).toBe(true);
    expect(sent).toContain("color: pink");
    await waitFor(() => expect(within(main()).queryByRole("button", { name: "保存" })).toBeNull());
    expect((await editor()).state.doc.toString()).toContain("color: pink");
  });

  test("放弃更改 restores the saved text", async () => {
    await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    setText(await editor(), "scratch");
    fireEvent.click(await within(main()).findByRole("button", { name: "放弃更改" }));
    await waitFor(async () => expect((await editor()).state.doc.toString()).toContain("name: relaydesk 客服"));
  });

  test("Ctrl+S saves", async () => {
    const r = await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    const put = vi.fn();
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT" && request.url.includes("/files/agent")) put();
    });
    const view = await editor();
    setText(view, view.state.doc.toString().replace("color: teal", "color: pink"));
    await within(main()).findByRole("button", { name: "保存" });
    fireEvent.keyDown(view.contentDOM, { key: "s", ctrlKey: true });
    await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("已保存")).toBeInTheDocument();
  });

  test("a failed save shows why and keeps the edit", async () => {
    const r = await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    r.server.use(
      http.put("*/api/agents/:agentId/files/:fileId", () =>
        HttpResponse.json({ error: { code: "invalid", message: "磁盘写满了" } }, { status: 422 }),
      ),
    );
    setText(await editor(), "---\nname: relaydesk 客服\n---\n新的口径。\n");
    fireEvent.click(await within(main()).findByRole("button", { name: "保存" }));
    expect(await within(main()).findByRole("alert")).toHaveTextContent("保存失败：磁盘写满了");
    expect(within(main()).getByRole("button", { name: "保存" })).toBeInTheDocument();
    expect((await editor()).state.doc.toString()).toContain("新的口径。");
  });

  test("after 放弃更改 a later change on the server shows, clean", async () => {
    const r = await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    setText(await editor(), "scratch");
    fireEvent.click(await within(main()).findByRole("button", { name: "放弃更改" }));
    const key = qk.agentFile("cs", "agent");
    const file = r.client.getQueryData<AgentFile>(key)!;
    r.client.setQueryData<AgentFile>(key, { ...file, content: `${file.content}\n- 新加的一条。\n` });
    await waitFor(async () => expect((await editor()).state.doc.toString()).toContain("新加的一条"));
    r.client.setQueryData<AgentFile>(key, { ...file, content: `${file.content}\n- 又一条。\n` });
    await waitFor(async () => expect((await editor()).state.doc.toString()).toContain("又一条"));
    expect(within(main()).queryByRole("button", { name: "保存" })).toBeNull();
  });

  test("a change on the server under an edit waits for 重新载入 or 仍要覆盖", async () => {
    const r = await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    const put = vi.fn();
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT" && request.url.includes("/files/agent")) put();
    });
    const view = await editor();
    setText(view, view.state.doc.toString().replace("color: teal", "color: pink"));
    const key = qk.agentFile("cs", "agent");
    const file = r.client.getQueryData<AgentFile>(key)!;
    r.client.setQueryData<AgentFile>(key, { ...file, content: `${file.content}\n- 别人加的。\n` });
    expect(await within(main()).findByText("这个文件在你编辑期间被修改过。")).toBeInTheDocument();
    expect(within(main()).getByRole("button", { name: "保存" })).toBeDisabled();
    fireEvent.keyDown((await editor()).contentDOM, { key: "s", ctrlKey: true });
    fireEvent.click(within(main()).getByRole("button", { name: "仍要覆盖" }));
    await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  });

  test("closing a tab with an unsaved edit asks, and 保存并关闭 writes the file", async () => {
    const r = await boot("#/doc/cs/agent?mode=pro", "评审 11:04 加了一行");
    let sent: string | null = null;
    r.server.events.on("request:start", async ({ request }) => {
      if (request.method === "PUT" && request.url.includes("/files/agent")) {
        sent = ((await request.clone().json()) as { content: string }).content;
      }
    });
    const view = await editor();
    setText(view, view.state.doc.toString().replace("color: teal", "color: pink"));
    const tab = await waitFor(() => {
      const t = [...document.querySelectorAll<HTMLElement>('[role="tab"]')].find((el) => el.textContent?.includes("SOUL"));
      if (!t?.querySelector(".tdot")) throw new Error("tab not dirty yet");
      return t;
    });
    fireEvent.click(within(tab).getByRole("button", { name: /^关闭/ }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("SOUL.md");
    fireEvent.click(within(dialog).getByRole("button", { name: "保存并关闭" }));
    await waitFor(() => expect(sent).toContain("color: pink"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  test("保存并关闭 refuses when the file changed under the edit", async () => {
    const r = await boot("#/doc/cs/agent?mode=pro", "评审 11:04 加了一行");
    const put = vi.fn();
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT" && request.url.includes("/files/agent")) put();
    });
    const view = await editor();
    setText(view, view.state.doc.toString().replace("color: teal", "color: pink"));
    await within(main()).findByRole("button", { name: "保存" });
    const key = qk.agentFile("cs", "agent");
    const file = r.client.getQueryData<AgentFile>(key)!;
    r.client.setQueryData<AgentFile>(key, { ...file, content: `${file.content}\n- 别人加的。\n` });
    const tab = [...document.querySelectorAll<HTMLElement>('[role="tab"]')].find((el) => el.textContent?.includes("SOUL"))!;
    fireEvent.click(within(tab).getByRole("button", { name: /^关闭/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "保存并关闭" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("文件在你编辑期间被修改过");
    expect(put).not.toHaveBeenCalled();
  });

  test("reviewer 撤销 calls the revert endpoint with the commit", async () => {
    const r = await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    let reverted: string | null = null;
    r.server.events.on("request:start", ({ request }) => {
      const m = /history\/([^/]+)\/revert/.exec(request.url);
      if (m) reverted = m[1]!;
    });
    fireEvent.click(within(main()).getByRole("button", { name: "撤销" }));
    await waitFor(() => expect(reverted).toBe("r1ev1ew"));
    expect(await screen.findByText("已撤销这次修改")).toBeInTheDocument();
  });

  test("history panel lists versions and restores by commit id", async () => {
    const r = await boot("#/doc/cs/agent", "评审 11:04 加了一行");
    fireEvent.click(await within(main()).findByRole("button", { name: /历史/ }));
    await within(main()).findByText("历史版本");
    await within(main()).findByText(/review: 补充客户报错先查上游状态/);
    // Prakta's own commits read in Chinese; a row opens to its diff.
    fireEvent.click(await within(main()).findByText("改了 SOUL.md"));
    fireEvent.click(within(main()).getByText(/review: 补充客户报错先查上游状态/));
    await waitFor(() => expect(main().querySelector(".hdiff .diff .a")?.textContent).toContain("先查上游状态"));

    let reverted: string | null = null;
    r.server.events.on("request:start", ({ request }) => {
      const m = /history\/([^/]+)\/revert/.exec(request.url);
      if (m) reverted = m[1]!;
    });
    const restore = within(main()).getAllByRole("button", { name: "恢复" });
    fireEvent.click(restore[restore.length - 1]!);
    await waitFor(() => expect(reverted).toBe("0f9e8d7c6b5a"));
  });

  test("USER.md opens via the owner id and is editable", async () => {
    await boot("#/doc/cs/owner");
    await within(main()).findByText("所有助手共用");
    expect((await editor()).state.doc.toString()).toContain("先说结论");
    expect(main().querySelector(".cm-content")?.getAttribute("contenteditable")).toBe("true");
  });

  test("a memory entry opens read-only", async () => {
    await boot("#/doc/cs/m0", "只读");
    expect(main().querySelector(".cm-content")?.getAttribute("contenteditable")).toBe("false");
    expect(within(main()).queryByRole("button", { name: "历史" })).toBeNull();
  });
});

describe("soulLooksValid", () => {
  test("accepts frontmatter with a name", () => {
    expect(soulLooksValid("---\nname: cs\n---\nbody")).toBe(true);
  });
  test("rejects missing frontmatter and colon-in-name", () => {
    expect(soulLooksValid("just body")).toBe(false);
    expect(soulLooksValid("---\nname: a:b\n---\nbody")).toBe(false);
  });
});
