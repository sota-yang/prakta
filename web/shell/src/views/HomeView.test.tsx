import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { SessionCreate, TaskCreate } from "../api/types";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
  vi.restoreAllMocks();
  localStorage.clear();
});

const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;
const box = () => within(main()).getByRole<HTMLTextAreaElement>("textbox", { name: "说说要做什么" });
const who = () => within(main()).getByTitle("交给谁");
const project = () => within(main()).queryByTitle("在哪个项目里做");
const branch = () => within(main()).getByTitle("在哪个分支上做");
const model = () => within(main()).getByRole("button", { name: /^模型：/ });

/** The home page, recording the conversations it starts. */
async function open(hash = "#/") {
  const r = renderApp(hash);
  cleanup = r.cleanup;
  const posted: Array<SessionCreate | TaskCreate> = [];
  r.server.events.on("request:start", ({ request }) => {
    if (request.method === "POST" && ["/api/sessions", "/api/tasks"].includes(new URL(request.url).pathname)) {
      void request.clone().json().then((b) => posted.push(b as SessionCreate | TaskCreate));
    }
  });
  await screen.findByRole("heading", { name: "今天要做什么？" });
  await waitFor(() => expect(model()).toBeInTheDocument());
  return { r, posted };
}

function send(text: string) {
  fireEvent.change(box(), { target: { value: text } });
  fireEvent.keyDown(box(), { key: "Enter" });
}

async function pick(opener: HTMLElement, name: RegExp | string) {
  fireEvent.click(opener);
  fireEvent.click(await screen.findByRole("menuitem", { name }));
}

describe("starting a conversation from the home page", () => {
  test("who takes it is worked out from the text and shown before sending", async () => {
    const { posted } = await open();
    expect(who()).toHaveTextContent("自动选助手");
    expect(project()).toBeNull();
    fireEvent.change(box(), { target: { value: "修一下 relaydesk 的超时" } });
    await waitFor(() => expect(who()).toHaveTextContent("自动 · Claude Code"), { timeout: 3000 });
    expect(project()).toHaveTextContent("relaydesk");
    fireEvent.keyDown(box(), { key: "Enter" });
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      kind: "worker",
      worker: "cc",
      project_id: "relaydesk",
      branch: { mode: "new", name: null },
      model: "claude-opus-5-5",
      effort: "high",
      read_only: false,
    });
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/w\/relaydesk\//));
  });

  test("something that is not code goes to the assistant, even when sent before the suggestion shows", async () => {
    const { posted } = await open();
    send("明天下午提醒我开会");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ bot_id: "main" });
  });

  test("when it cannot be worked out, the owner's assistant takes it", async () => {
    const { r, posted } = await open();
    r.server.use(http.post("*/api/sessions/target", () => HttpResponse.json({ error: { code: "internal", message: "x" } }, { status: 500 })));
    send("修一下超时");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ bot_id: "main" });
  });

  test("a coding agent without a project asks for one and keeps the text", async () => {
    const { r, posted } = await open();
    r.server.use(
      http.post("*/api/sessions/target", () =>
        HttpResponse.json({ kind: "worker", id: "cc", project_id: null, reason: "要改代码", picked: true }),
      ),
    );
    send("修一下超时");
    expect(await screen.findByText("先选在哪个项目里做")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("menuitem", { name: "relaydesk" }));
    expect(box()).toHaveValue("修一下超时");
    expect(posted).toHaveLength(0);
    fireEvent.keyDown(box(), { key: "Enter" });
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ worker: "cc", project_id: "relaydesk", prompt: "修一下超时" });
  });

  test("a failed start keeps what was typed", async () => {
    const { r } = await open("#/?who=main");
    r.server.use(http.post("*/api/tasks", () => HttpResponse.json({ error: { code: "internal", message: "x" } }, { status: 500 })));
    send("记一下");
    expect(await screen.findByText("没能开始，写的内容还在")).toBeInTheDocument();
    expect(box()).toHaveValue("记一下");
  });
});

describe("what simple and pro mode offer", () => {
  test("simple mode picks a quick tier and has no branch or read-only", async () => {
    const { posted } = await open("#/?who=cc&project=relaydesk");
    expect(within(main()).queryByTitle("在哪个分支上做")).toBeNull();
    expect(within(main()).queryByRole("button", { name: "只读" })).toBeNull();
    expect(model()).toHaveTextContent("深入");
    await pick(model(), /^快速/);
    expect(model()).toHaveTextContent("快速");
    send("改个错字");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ model: "claude-haiku-5-5", effort: "low" });
  });

  test("pro mode picks a model with its effort, a branch and read-only", async () => {
    const { posted } = await open("#/?mode=pro&who=cc&project=relaydesk");
    expect(model()).toHaveTextContent("Opus 5.5 · 高");
    fireEvent.click(model());
    const picker = await screen.findByRole("dialog", { name: "选择模型" });
    fireEvent.click(within(picker).getByRole("button", { name: "Fable 5.2" }));
    fireEvent.click(within(picker).getByRole("radio", { name: "最高" }));
    fireEvent.click(within(picker).getByRole("button", { name: "完成" }));
    expect(model()).toHaveTextContent("Fable 5.2 · 最高");
    await pick(branch(), /quota-reset-hint/);
    const readOnly = within(main()).getByRole("button", { name: "只读" });
    fireEvent.click(readOnly);
    expect(readOnly).toHaveAttribute("aria-pressed", "true");
    send("看一遍");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      model: "claude-fable-5-2",
      effort: "max",
      read_only: true,
      branch: { mode: "existing", name: "quota-reset-hint" },
    });
  });

  test("reading the local code turns back to editing when a new branch is picked", async () => {
    const { posted } = await open("#/?who=cc&project=relaydesk&branch=%40base&readonly=1");
    expect(await within(main()).findByRole("button", { name: "只读" })).toHaveAttribute("aria-pressed", "true");
    await pick(branch(), /^新分支(?!，)/);
    expect(within(main()).queryByRole("button", { name: "只读" })).toBeNull();
    send("改个错字");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ branch: { mode: "new" }, read_only: false });
  });

  test("read-only set in pro mode stays in sight in simple mode", async () => {
    const { posted } = await open("#/?who=cc&project=relaydesk&branch=quota-reset-hint&readonly=1");
    fireEvent.click(await within(main()).findByRole("button", { name: "只读" }));
    send("改个错字");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ read_only: false });
  });

  test("a new branch can be named", async () => {
    vi.spyOn(window, "prompt").mockReturnValue(" quota-hint ");
    const { posted } = await open("#/?mode=pro&who=cc&project=relaydesk");
    await pick(branch(), "新分支，自己起名");
    expect(branch()).toHaveTextContent("quota-hint");
    send("额度页加一行");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ branch: { mode: "new", name: "quota-hint" } });
  });

  test("another coding agent's model hands the work to that agent", async () => {
    const { posted } = await open("#/?mode=pro&who=cc&project=relaydesk");
    fireEvent.click(model());
    const picker = await screen.findByRole("dialog", { name: "选择模型" });
    fireEvent.click(within(within(picker).getByRole("group", { name: "Codex" })).getByRole("button", { name: "GPT-5.6-Terra" }));
    expect(await screen.findByText("改由 Codex 来做")).toBeInTheDocument();
    expect(who()).toHaveTextContent("Codex");
    send("写个脚本");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ worker: "codex", model: "gpt-5.6-terra", effort: "high" });
  });
});

describe("the rest of the home page", () => {
  test("a link to another project starts a fresh form", async () => {
    await open("#/?who=main");
    expect(who()).toHaveTextContent("我的助理");
    window.history.replaceState(null, "", "#/?who=cc&project=relaydesk");
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    await waitFor(() => expect(project()).toHaveTextContent("relaydesk"));
    expect(who()).toHaveTextContent("Claude Code");
  });

  test("a suggestion fills the box and the suggestions go", async () => {
    await open();
    const first = await waitFor(() => {
      const b = main().querySelector<HTMLButtonElement>(".suggestions button");
      expect(b).not.toBeNull();
      return b!;
    });
    fireEvent.click(first);
    expect(box()).toHaveValue(first.textContent!);
    expect(main().querySelector(".suggestions")).toBeNull();
  });

  test("a question is answered in place", async () => {
    const { r } = await open();
    const waiting = await within(main()).findByRole("region", { name: "需要你" });
    const before = within(waiting).getAllByRole("region").length;
    const answered: string[] = [];
    r.server.events.on("request:start", ({ request }) => {
      const m = /\/api\/asks\/([^/]+)\/answer$/.exec(new URL(request.url).pathname);
      if (request.method === "POST" && m) answered.push(m[1]!);
    });
    fireEvent.click(within(within(waiting).getByRole("region", { name: /合并 PR #41/ })).getAllByRole("button", { name: /合并/ })[0]!);
    await waitFor(() => expect(answered).toHaveLength(1));
    await waitFor(() => expect(within(waiting).getAllByRole("region").length).toBeLessThan(before));
    expect(screen.getByRole("heading", { name: "今天要做什么？" })).toBeInTheDocument();
  });

  test("without a coding agent it says where to connect one", async () => {
    const { r } = await open();
    r.server.use(http.get("*/api/workers", () => HttpResponse.json({ items: [] })));
    await r.client.invalidateQueries({ queryKey: ["workers"] });
    fireEvent.click(await screen.findByRole("button", { name: "去连接一个" }));
    await waitFor(() => expect(window.location.hash).toBe("#/plug"));
  });
});
