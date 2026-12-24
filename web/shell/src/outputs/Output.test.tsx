import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { applyLiveFrame } from "../api/liveCache";
import type { LiveDataFrame, OutputDetail } from "../api/types";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { beside, choose, click, dialog, page, type, visit } from "../test/user";
import { withoutHtml } from "./viewers";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, prepare?: (world: MockWorld) => void) => {
  const r = await renderApp(hash, { prepare });
  cleanup = r.cleanup;
  return r;
};

/** Selects words in the document the way dragging over them does. */
async function select(at: HTMLElement) {
  const range = document.createRange();
  range.selectNodeContents(at);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  await act(async () => {
    fireEvent.mouseUp(at);
    await new Promise((done) => setTimeout(done));
  });
}

async function note(text: string) {
  type(await screen.findByRole("textbox", { name: "这里怎么改" }), text);
  await click(screen.getByRole("button", { name: "加上" }));
}

const FEEDBACK = "#/t/k-feedback";
const comments = (world: MockWorld) => world.writes.find((w) => w.path.endsWith("/comments"));

describe("a document a Bot made", () => {
  test("words are selected, commented on, and all comments go out together", async () => {
    const r = await open(FEEDBACK);
    const [first, second] = [...(await beside().findByRole("heading", { level: 1 })).parentElement!.querySelectorAll<HTMLElement>("li, td")];
    await select(first!);
    await click(screen.getByRole("button", { name: "写意见" }));
    await note("写短点");
    await select(second!);
    await click(screen.getByRole("button", { name: "写意见" }));
    await note("这条去掉");
    await click(beside().getByRole("button", { name: "让它改这 2 处" }));
    await waitFor(() => expect(comments(r.world)).toBeDefined());
    expect(comments(r.world)).toMatchObject({
      path: "/api/outputs/o-feedback/comments",
      body: { version: 1, comments: [{ place: first!.textContent!.trim(), text: "写短点" }, { text: "这条去掉" }] },
    });
    await waitFor(() => expect(beside().queryByText("写短点")).not.toBeInTheDocument());
  });

  test("a comment being written stays with the words it is about", async () => {
    await open(FEEDBACK);
    const [one, other] = (await beside().findByRole("heading", { level: 1 })).parentElement!.querySelectorAll<HTMLElement>("li, td");
    await select(one!);
    await click(screen.getByRole("button", { name: "写意见" }));
    type(await screen.findByRole("textbox", { name: "这里怎么改" }), "写短点");
    await select(other!);
    await click(screen.getByRole("button", { name: "加上" }));
    expect(beside().getByText("写短点").parentElement).toHaveTextContent(one!.textContent!.slice(0, 20));
  });

  test("comments that did not go out are kept, also over a look at another page", async () => {
    const r = await open(FEEDBACK);
    const item = (await beside().findByRole("heading", { level: 1 })).parentElement!.querySelector<HTMLElement>("li, td")!;
    await select(item);
    await click(screen.getByRole("button", { name: "写意见" }));
    await note("写短点");
    r.server.use(http.post("*/api/outputs/:id/comments", () => HttpResponse.json({ error: { code: "x", message: "x" } }, { status: 500 }), { once: true }));
    await click(beside().getByRole("button", { name: "让它改这 1 处" }));
    expect(await screen.findByText("没发出去，请重试")).toBeInTheDocument();
    await visit("#/tasks");
    await visit(FEEDBACK);
    expect(await beside().findByText("写短点")).toBeInTheDocument();
  });

  test("one made in a Bot's own chat, or in a chat with others, opens beside it", async () => {
    const prepare = (world: MockWorld) => {
      const made = world.get<{ items: Array<{ kind: string }> }>("/api/sessions/k-feedback/entries").items.find((e) => e.kind === "output")!;
      for (const id of ["dm-cs", "cs-group"]) {
        const page = world.get<{ items: object[] }>(`/api/sessions/${id}/entries`);
        page.items.push({ ...made, id: `${id}#900`, seq: 900, session_id: id });
      }
    };
    await open("#/b/cs", prepare);
    await click(page().findByRole("button", { name: /上周用户反馈/ }));
    expect(await beside().findByRole("heading", { level: 2, name: "上周用户反馈" })).toBeInTheDocument();
    await visit("#/b/cs/talk/cs-group");
    await click(beside().findByRole("button", { name: "我自己回" }));
    await click(beside().findByRole("button", { name: /上周用户反馈/ }));
    expect(await beside().findByRole("heading", { level: 2, name: "上周用户反馈" })).toBeInTheDocument();
    await click(beside().getByRole("button", { name: "放大" }));
    expect(document.querySelector("aside")).toHaveClass("full");
    await click(beside().getByRole("button", { name: "返回" }));
    expect(document.querySelector("aside")).not.toHaveClass("full");
    // What is typed there would go to someone else otherwise.
    expect(await beside().findByRole("button", { name: "我自己回" })).toHaveAttribute("aria-pressed", "true");
    // Coming back to it later, the first words are for the Bot again.
    await visit("#/tasks");
    await visit("#/b/cs/talk/cs-group");
    expect(await beside().findByRole("button", { name: "我自己回" })).toHaveAttribute("aria-pressed", "false");
  });

  test("a new version shows by itself; an older one can be looked at and taken back", async () => {
    const r = await open(FEEDBACK);
    await beside().findByRole("button", { name: "「上周用户反馈」的更多操作" });
    act(() => void r.world.saveOutput("o-feedback", { text: "# 只剩一句\n\n额度每天 0 点重置。" }));
    expect(await beside().findByRole("heading", { name: "只剩一句" })).toBeInTheDocument();
    await choose(beside().getByRole("button", { name: "看哪一版" }), /^第 1 版/);
    expect(await beside().findByText("你在看第 1 版")).toBeInTheDocument();
    expect(beside().queryByText(/选中一段字/)).not.toBeInTheDocument();
    await click(beside().getByRole("button", { name: "退回这一版" }));
    expect(await screen.findByText("退回第 1 版的内容，存成了第 3 版")).toBeInTheDocument();
    expect(r.world.get<OutputDetail>("/api/outputs/o-feedback").versions.map((v) => v.from_version)).toEqual([null, null, 1]);
  });

  test("it is renamed and deleted from its menu", async () => {
    const r = await open(FEEDBACK);
    const more = () => beside().findByRole("button", { name: /的更多操作$/ });
    await choose(more(), "改名");
    type((await dialog()).getByRole("textbox", { name: "名字" }), "反馈");
    await click((await dialog()).getByRole("button", { name: "好" }));
    await waitFor(() => expect(r.world.writes).toContainEqual({ method: "PATCH", path: "/api/outputs/o-feedback", body: { title: "反馈" } }));
    await choose(more(), "删掉");
    await click((await dialog()).getByRole("button", { name: "删掉" }));
    await waitFor(() => expect(r.world.writes.at(-1)).toMatchObject({ method: "DELETE", path: "/api/outputs/o-feedback" }));
  });

  test("HTML around its words is not shown as words; code keeps it", () => {
    expect(withoutHtml("<div align=center>\n\n# 名字\n</div>\n<!-- 注 -->\n```html\n<div>\n```\n")).toBe("\n\n# 名字\n\n```html\n<div>\n```\n");
  });
});

describe("a page a Bot made", () => {
  test("runs in an origin of its own, and a click in it becomes a comment", async () => {
    const r = await open("#/t/k-traffic");
    const frame = await beside().findByTitle<HTMLIFrameElement>("一周请求量");
    // Without `allow-same-origin` it has no cookies and no way to the API.
    expect(frame.getAttribute("sandbox")!.split(" ").sort()).toEqual(["allow-downloads", "allow-forms", "allow-popups", "allow-scripts"]);
    await click(beside().getByRole("button", { name: "批注" }));
    const picked = { path: "h1", name: "标题「一周请求量」", left: 10, top: 10, height: 20 };
    const say = (source: Window | null) =>
      act(async () => {
        window.dispatchEvent(new MessageEvent("message", { data: { prakta: { picked } }, source }));
        await Promise.resolve();
      });
    await say(window);
    expect(screen.queryByRole("form")).not.toBeInTheDocument();
    await say(frame.contentWindow);
    expect(within(screen.getByRole("form")).getByText("标题「一周请求量」")).toBeInTheDocument();
    await note("字大一点");
    await click(beside().getByRole("button", { name: "让它改这 1 处" }));
    await waitFor(() =>
      expect(comments(r.world)?.body).toEqual({ version: 1, comments: [{ place: "标题「一周请求量」", text: "字大一点", path: "h1" }] }),
    );
  });
});

test("an image is commented on where it is clicked, and shows where", async () => {
  const r = await open(`${FEEDBACK}?open=o:o-feedback`, (world) => {
    const versions = world.get<OutputDetail>("/api/outputs/o-feedback").versions.map((v) => ({ ...v, kind: "image" as const, name: "封面.png" }));
    world.change<OutputDetail>("/api/outputs/o-feedback", { kind: "image", name: "封面.png", versions });
  });
  const picture = await beside().findByRole("img", { name: "上周用户反馈" });
  picture.getBoundingClientRect = () => new DOMRect(100, 50, 400, 200);
  const at = { clientX: 200, clientY: 150 };
  fireEvent.click(picture, at);
  expect(screen.queryByRole("form")).not.toBeInTheDocument();
  await click(beside().getByRole("button", { name: "批注" }));
  fireEvent.click(picture, at);
  await note("这里留白");
  expect(picture.parentElement!.querySelector("i")).toHaveStyle({ left: "25%", top: "50%" });
  await click(beside().getByRole("button", { name: "让它改这 1 处" }));
  await waitFor(() => expect(comments(r.world)?.body).toEqual({ version: 1, comments: [{ place: "从左 25%、从上 50% 的位置", text: "这里留白" }] }));
});

describe("a file", () => {
  const asFile = (name: string, opener: string | null) => (world: MockWorld) => {
    const output = world.get<OutputDetail>("/api/outputs/o-feedback");
    const versions = output.versions.map((v) => ({ ...v, kind: "file" as const, name }));
    world.change<OutputDetail>("/api/outputs/o-feedback", { kind: "file", name, opener, versions });
  };

  test("that a plugin opens shows its pages, each to be commented on", async () => {
    const r = await open(`${FEEDBACK}?open=o:o-feedback`, asFile("周报.pptx", "slides.deck"));
    r.server.use(
      http.get("*/api/outputs/o-feedback/opened", () =>
        HttpResponse.json({
          files_url: "/files/9-ab/o-feedback/1/work/slides.deck/",
          shape: { type: "pages", pages: [{ title: "封面", image: "页 1.png", spots: [] }, { title: "结论", spots: [{ name: "标题", x: 0.1, y: 0.1, width: 0.5, height: 0.1, text: "结论" }] }] },
        }),
      ),
    );
    const cover = await beside().findByRole("region", { name: "第 1 页：封面" });
    expect(cover.querySelector("img")).toHaveAttribute("src", "/files/9-ab/o-feedback/1/work/slides.deck/%E9%A1%B5%201.png");
    await click(beside().getByRole("button", { name: "批注" }));
    await click(beside().getByRole("button", { name: "给第 2 页：标题写意见" }));
    await note("改成问句");
    await click(beside().getByRole("button", { name: "让它改这 1 处" }));
    await waitFor(() => expect(comments(r.world)?.body).toEqual({ version: 1, comments: [{ place: "第 2 页：标题", text: "改成问句" }] }));
  });

  test("of plain text is shown by a plugin that opens its kind", async () => {
    const r = await open(`${FEEDBACK}?open=o:o-feedback`, (world) => void world.change<OutputDetail>("/api/outputs/o-feedback", { opener: "tables.csv" }));
    r.server.use(
      http.get("*/api/outputs/o-feedback/opened", () => HttpResponse.json({ files_url: "/files/9-ab/o-feedback/1/work/tables.csv/", shape: { type: "pages", pages: [{ title: "表", spots: [] }] } })),
    );
    expect(await beside().findByRole("region", { name: "第 1 页：表" })).toBeInTheDocument();
    expect(beside().getByRole("button", { name: "批注" })).toBeInTheDocument();
  });

  test("that nothing opens can still be downloaded", async () => {
    await open(`${FEEDBACK}?open=o:o-feedback`, asFile("模型.blend", null));
    expect(await beside().findByRole("link", { name: "下载" })).toHaveAttribute("href", "/api/outputs/o-feedback/download");
    expect(beside().getByText(/还没有插件能打开/)).toBeInTheDocument();
    expect(beside().queryByRole("button", { name: "批注" })).not.toBeInTheDocument();
  });
});

describe("code changes", () => {
  test("show line by line; comments on lines go to the Bot, and the branch can be merged there", async () => {
    const r = await open("#/t/k-quota?open=o:changes-wquota");
    await click((await beside().findAllByRole("button", { expanded: false }))[0]!);
    const [line, another] = beside().getAllByRole("button", { name: /^给 .* 行写意见$/ });
    await click(line!);
    const place = screen.getByRole("form", { name: /的意见$/ }).getAttribute("aria-label");
    type(screen.getByRole("textbox", { name: "这里怎么改" }), "换个");
    // What is being written stays with its line.
    await click(another!);
    expect(screen.getByRole("form", { name: /的意见$/ })).toHaveAttribute("aria-label", place);
    await note("换个说法");
    expect(beside().getAllByText("换个说法")).toHaveLength(2);
    await click(beside().getByRole("button", { name: "让它改这 1 处" }));
    await waitFor(() => expect(comments(r.world)).toMatchObject({ path: "/api/outputs/changes-wquota/comments" }));
    const { comments: said, ...rest } = comments(r.world)!.body as { comments: Array<{ place: string }> };
    expect(rest).toEqual({});
    expect(said[0]!.place).toMatch(/:\d+(（原来的行）)?$/);
    expect(beside().getByRole("button", { name: /^合并/ })).toBeInTheDocument();
  });

  test("once merged stay on screen as they were, and cannot be merged again", async () => {
    const r = await open("#/t/k-quota?open=o:changes-wquota");
    await click(await beside().findByRole("button", { name: /^合并到/ }));
    const project = r.world.get<{ items: Array<{ id: string }> }>("/api/projects").items.find((p) => p.id === "relaydesk")!;
    r.server.use(
      http.post("*/api/projects/relaydesk/branches/:branch/merge", () => HttpResponse.json({ merged: true, branch: "b", conflicts: [] })),
      http.get("*/api/projects/relaydesk/branches/:branch/:read", () => HttpResponse.json({ error: { code: "not_found", message: "no branch" } }, { status: 404 })),
    );
    await click((await dialog()).getByRole("button", { name: "合并" }));
    act(() => applyLiveFrame(r.client, { type: "data", topic: "projects", op: "upsert", data: project } as unknown as LiveDataFrame));
    expect(await beside().findByText(/^合并到 main 了/)).toBeInTheDocument();
    await visit("#/t/k-quota?open=all");
    await visit("#/t/k-quota?open=o:changes-wquota");
    expect(await beside().findByText("这个分支已经合并或删掉了")).toBeInTheDocument();
    expect(beside().getAllByRole("button", { expanded: false }).length).toBeGreaterThan(0);
    expect(beside().queryByRole("button", { name: /^合并/ })).not.toBeInTheDocument();
  });
});
