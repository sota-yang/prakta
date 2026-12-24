// What the owner typed is theirs: a refusal, a crossing change or a slip costs none of it.
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import type { FileContent } from "../api/types";
import type { MockWorld } from "../mock/world";
import { beside, choose, click, dialog, page, retype, send, type, visit } from "../test/user";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, prepare?: (world: MockWorld) => void) => {
  const r = await renderApp(hash, { prepare });
  cleanup = r.cleanup;
  return r;
};
const refusal = (status: number, message = "x") => () => HttpResponse.json({ error: { code: "x", message } }, { status });

// CodeMirror has no layout in jsdom; its text is changed the way the editor's own view does.
async function rewrite(text: string) {
  const { EditorView } = await import("@codemirror/view");
  const view = EditorView.findFromDOM(await waitFor(() => document.querySelector<HTMLElement>(".cm-editor")!))!;
  act(() => view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } }));
}
const editorText = () => document.querySelector(".cm-content")?.textContent;

test("a box that could not be sent stays open with what was filled in, and says why", async () => {
  const r = await open("#/skills");
  r.server.use(http.post("*/api/skills", refusal(422, "已经有同名的技能了"), { once: true }));
  await click(page().findByRole("button", { name: "写一个" }));
  const box = await dialog();
  type(box.getByRole("textbox", { name: "名字" }), "退款");
  type(box.getByRole("textbox", { name: "什么时候用" }), "有人要退款时");
  type(box.getByRole("textbox", { name: "步骤" }), "1. 先查单");
  await click(box.getByRole("button", { name: "写好了" }));
  expect(await box.findByRole("alert")).toHaveTextContent("已经有同名的技能了");
  expect(box.getByRole("textbox", { name: "步骤" })).toHaveValue("1. 先查单");
});

test("an answer in the owner's own words comes back when it did not go through", async () => {
  const r = await open("#/t/k-quota");
  r.server.use(http.post("*/api/asks/:id/answer", refusal(500)));
  const box = await page().findByRole("textbox", { name: "或者直接说你的想法" });
  await send(box, "先别合，等我看完");
  await waitFor(() => expect(box).toHaveValue("先别合，等我看完"));
});

test("a text that saves itself keeps what was typed when it could not be saved", async () => {
  const r = await open("#/b/cs/soul");
  // Long enough for the page to show it as saved first.
  r.server.use(http.patch("*/api/agents/cs", () => delay(50).then(refusal(500))));
  const part = await page().findByRole("textbox", { name: "你是谁" });
  retype(part, "你只管退款。");
  expect(await screen.findByText("没存上，请重试")).toBeInTheDocument();
  await act(() => r.client.refetchQueries());
  expect(page().getByRole("textbox", { name: "你是谁" })).toHaveValue("你只管退款。");
});

test("with the server away, a text that saves itself is sent again when it is left again", async () => {
  const r = await open("#/b/cs/soul");
  const told = () => r.world.get<{ soul: { body_md: string } }>("/api/agents/cs").soul.body_md;
  const before = told();
  const part = await page().findByRole("textbox", { name: "你是谁" });
  r.server.use(http.patch("*/api/agents/cs", () => delay(50).then(refusal(502))), http.get("*/api/agents/cs", refusal(502)));
  retype(part, "你只管退款。");
  expect(await screen.findByText("没存上，请重试")).toBeInTheDocument();
  const { soul } = r.client.getQueryData<{ soul: { body_md: string } }>(["agent", "cs"])!;
  expect(soul.body_md).toBe(before);
  r.server.resetHandlers();
  fireEvent.blur(part);
  await waitFor(() => expect(told()).toContain("你只管退款。"));
});

test("a heading written into a part becomes a part of its own, once", async () => {
  const r = await open("#/b/cs/soul");
  const told = () => r.world.get<{ soul: { body_md: string } }>("/api/agents/cs").soul.body_md;
  const part = await page().findByRole("textbox", { name: "你是谁" });
  // Long enough for the page to show it as saved first; the mock answers after this.
  r.server.use(http.patch("*/api/agents/cs", () => delay(50).then(() => undefined)));
  retype(part, "你只管退款。\n\n## 语气\n短一点");
  expect(await page().findByRole("textbox", { name: "语气" })).toHaveValue("短一点");
  await waitFor(() => expect(page().getByRole("textbox", { name: "你是谁" })).toHaveValue("你只管退款。"));
  fireEvent.blur(page().getByRole("textbox", { name: "你是谁" }));
  await act(() => delay(50));
  expect(told().match(/^## 语气$/gm)).toHaveLength(1);
});

test("words kept as they were beside a new heading do not bring it back", async () => {
  const r = await open("#/b/cs/soul");
  const told = () => r.world.get<{ soul: { body_md: string } }>("/api/agents/cs").soul.body_md;
  const part = await page().findByRole<HTMLTextAreaElement>("textbox", { name: "你是谁" });
  const before = part.value;
  retype(part, `${before}\n\n## 语气\n短一点`);
  expect(await page().findByRole("textbox", { name: "语气" })).toHaveValue("短一点");
  await waitFor(() => expect(part).toHaveValue(before));
  retype(part, `${before}还管退款。`);
  await waitFor(() => expect(told()).toContain("还管退款。"));
  expect(told().match(/^## 语气$/gm)).toHaveLength(1);
});

test("what is being sent is not cancelled, and leads nowhere once the owner went on", async () => {
  const r = await open("#/bots");
  let answer = () => {};
  r.server.use(
    http.post("*/api/agents", async () => {
      await new Promise<void>((done) => (answer = done));
      return HttpResponse.json({ ...r.world.get<object>("/api/agents/cs"), id: "bills" } as never, { status: 201 });
    }),
  );
  await click(page().findByRole("button", { name: "新建 Bot" }));
  const box = await dialog();
  type(box.getByRole("textbox", { name: "名字" }), "对账");
  await click(box.getByRole("button", { name: "新建" }));
  expect(box.getByRole("button", { name: "取消" })).toBeDisabled();
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  await visit("#/settings");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await act(async () => {
    answer();
    await delay(50);
  });
  expect(window.location.hash).toBe("#/settings");
});

test("several lines are not lost to one key", async () => {
  await open("#/skills");
  await click(page().findByRole("button", { name: "写一个" }));
  const box = await dialog();
  type(box.getByRole("textbox", { name: "步骤" }), "1. 先查单\n2. 再退");
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(box.getByRole("textbox", { name: "步骤" })).toHaveValue("1. 先查单\n2. 再退");
  await click(box.getByRole("button", { name: "取消" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

const README = "/api/projects/relaydesk/branches/main/files/README.md";
const readme = (content: string, sha256: string): FileContent => ({ path: "README.md", content, sha256, language: "markdown" });

test("a file a Worker rewrote meanwhile is not written over unasked; saying no keeps the edit", async () => {
  const r = await open("#/r/relaydesk/files?file=README.md", (world) => world.set(README, readme("# 旧的", "one")));
  const tries: unknown[] = [];
  r.server.use(
    http.put(`*${README}`, async ({ request }) => {
      tries.push(await request.json());
      return refusal(409)();
    }),
  );
  await click(beside().findByRole("button", { name: "改字" }));
  r.world.set(README, readme("# Worker 写的", "two"));
  await act(() => r.client.refetchQueries());
  await rewrite("# 我写的");
  await click(beside().getByRole("button", { name: "存好" }));
  const asked = await dialog();
  expect(tries).toEqual([{ content: "# 我写的", base_sha: "one", force: false }]);
  await click(asked.getByRole("button", { name: "取消" }));
  expect(editorText()).toBe("# 我写的");
});

test("a new version that comes in while a text is corrected is told, and both are kept", async () => {
  const r = await open("#/t/k-feedback");
  await choose(beside().findByRole("button", { name: "「上周用户反馈」的更多操作" }), "直接改字");
  // Whatever else the task makes meanwhile, the correction stays open.
  expect(window.location.hash).toContain("open=o%3Ao-feedback");
  await rewrite("# 我改的");
  act(() => void r.world.saveOutput("o-feedback", { text: "# Bot 改的" }));
  const bases: unknown[] = [];
  r.server.use(
    http.post("*/api/outputs/o-feedback/versions", async ({ request }) => {
      const { base } = (await request.json()) as { base: number };
      bases.push(base);
      return base === 2 ? HttpResponse.json(r.world.saveOutput("o-feedback", { text: "# 我改的" }) as never, { status: 201 }) : refusal(409)();
    }),
  );
  expect(editorText()).toBe("# 我改的");
  await click(beside().getByRole("button", { name: "存成新的一版" }));
  await click((await dialog()).getByRole("button", { name: "存我的" }));
  expect(await beside().findByRole("heading", { name: "我改的" })).toBeInTheDocument();
  expect(bases).toEqual([1, 2]);
});

test("a change worked out for older instructions cannot undo what came since", async () => {
  const r = await open("#/b/cs/soul");
  const told = () => r.world.get<{ soul: { body_md: string } }>("/api/agents/cs").soul.body_md;
  const before = told();
  const wish = async (text: string) => {
    r.server.use(http.post("*/api/agents/cs/reworded", () => HttpResponse.json({ persona: `${before}\n- ${text}` })));
    await send(beside().getByRole("textbox", { name: "比如：退款都先问我" }), text);
    await beside().findByText(`- ${text}`);
  };
  await click(beside().findByRole("button", { name: "说哪里要改" }));
  await wish("回复短一点");
  await wish("先道歉");
  await click(beside().getAllByRole("button", { name: "就这样改" })[0]!);
  await waitFor(() => expect(told()).toContain("回复短一点"));
  expect(await beside().findByText(/这条不能直接用了/)).toBeInTheDocument();
  expect(beside().queryByRole("button", { name: "就这样改" })).not.toBeInTheDocument();
});

test("the first questions never write a file they could not read", async () => {
  const r = await open("#/start");
  r.client.removeQueries({ queryKey: ["owner"] });
  let reads = 0;
  r.server.use(http.get("*/api/owner/profile", () => (reads++, refusal(500)())));
  await act(() => r.client.resetQueries());
  const box = await page().findByRole("textbox", { name: /^(比如|现在记着)/ });
  await send(box, "小林");
  await waitFor(() => expect(box).toHaveValue("小林"));
  expect(reads).toBeGreaterThan(1);
  expect(r.world.writes).toEqual([]);
});

test("an example goes under what is typed already, and takes the place of another example", async () => {
  await open("#/new", (world) =>
    world.set("/api/plugins", {
      items: world.get<{ items: object[] }>("/api/plugins").items.map((p, i) => ({ ...p, enabled: true, error: null, examples: i ? [] : ["看看 PR", "总结新闻"] })),
    }),
  );
  const box = await page().findByRole("textbox", { name: "说说要做什么" });
  await click(page().getByRole("button", { name: "看看 PR" }));
  await click(page().getByRole("button", { name: "总结新闻" }));
  expect(box).toHaveValue("总结新闻");
  type(box, "用英文");
  await click(page().getByRole("button", { name: "看看 PR" }));
  expect(box).toHaveValue("用英文\n看看 PR");
});
