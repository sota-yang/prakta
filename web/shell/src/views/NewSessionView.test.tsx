import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import type { SessionCreate, Worker } from "../api/types";
import { renderApp } from "../test/renderApp";
import { workerModel } from "./NewSessionView";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const newv = () => document.querySelector<HTMLElement>(".newv")!;
const menu = async () => {
  await waitFor(() => expect(document.querySelector(".menu")).not.toBeNull());
  return document.querySelector<HTMLElement>(".menu")!;
};

/** The New view on relaydesk with Claude Code chosen, recording what it posts. */
async function openOnProject() {
  const r = renderApp("#/new?who=cc&project=relaydesk");
  cleanup = r.cleanup;
  const posted: SessionCreate[] = [];
  r.server.events.on("request:start", ({ request }) => {
    if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
      void request.clone().json().then((b) => posted.push(b as SessionCreate));
    }
  });
  await waitFor(() => expect(newv()).not.toBeNull());
  await within(newv()).findByRole("button", { name: "分支" });
  await waitFor(() => expect(r.client.getQueryData(["branches", "relaydesk"])).toBeDefined());
  return { r, posted };
}

function send(text: string) {
  const box = screen.getByPlaceholderText("输入要做的事，例如：在额度页加一行，显示下次重置时间");
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: "Enter" });
}

describe("New view: branches, models, read-only", () => {
  test("a new branch takes the name typed beside its picker", async () => {
    const { r, posted } = await openOnProject();
    fireEvent.change(within(newv()).getByLabelText("新分支的名字"), { target: { value: "quota-hint" } });
    send("额度页加一行");
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/s\/n/));
    expect(posted[0]!.branch).toEqual({ mode: "new", name: "quota-hint" });
    const created = r.world.db.sessions.get(window.location.hash.slice(4))!;
    expect(created.place.branch).toBe("quota-hint");
  });

  test("an existing branch of the project can be picked", async () => {
    const { posted } = await openOnProject();
    fireEvent.click(within(newv()).getByRole("button", { name: "分支" }));
    const m = await menu();
    expect(within(m).getByText("新建分支")).toBeInTheDocument();
    fireEvent.click(await within(m).findByText("quota-reset-hint"));
    expect(within(newv()).getByRole("button", { name: "分支" })).toHaveTextContent("quota-reset-hint");
    expect(within(newv()).queryByLabelText("新分支的名字")).toBeNull();
    send("接着做");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]!.branch).toEqual({ mode: "existing", name: "quota-reset-hint" });
  });

  test("the model menu lists the worker's own models; 只看不改 is its own toggle", async () => {
    const { posted } = await openOnProject();
    const model = within(newv()).getByRole("button", { name: "模型" });
    expect(model).toHaveTextContent("claude-opus-5-5");
    fireEvent.click(model);
    const m = await menu();
    const labels = [...m.querySelectorAll(".mi")].map((b) => b.textContent);
    expect(labels).toEqual(["claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"]);
    fireEvent.click(within(m).getByText("claude-sonnet-5-5"));
    const ro = within(newv()).getByRole("button", { name: "只读" });
    expect(ro).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(ro);
    expect(ro).toHaveAttribute("aria-pressed", "true");
    send("看一遍");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ model: "claude-sonnet-5-5", read_only: true, worker: "cc" });
  });

  test("a default the engine does not list is never shown", () => {
    const w = { id: "noeta", name: "noeta", model_choices: ["demo"], default_model: "sonnet" } as Worker;
    expect(workerModel(w, null)).toBe("demo");
    expect(workerModel(w, "demo")).toBe("demo");
    expect(workerModel({ ...w, model_choices: [] }, null)).toBeNull();
  });

  test("a project deep link updates an already-open new view", async () => {
    const r = renderApp("#/new?who=main");
    cleanup = r.cleanup;
    const posted: SessionCreate[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
        void request.clone().json().then((b) => posted.push(b as SessionCreate));
      }
    });
    await waitFor(() => expect(newv()).not.toBeNull());
    await within(newv()).findByText("我的助理");

    window.history.replaceState(null, "", "#/new?who=cc&project=relaydesk");
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    await within(newv()).findByRole("button", { name: "分支" });

    send("发到新链接指定的项目");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ kind: "worker", worker: "cc", project_id: "relaydesk" });
  });

  test("an agent submission starts a fresh task with task:true", async () => {
    const r = renderApp("#/new?who=main");
    cleanup = r.cleanup;
    const posted: SessionCreate[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
        void request.clone().json().then((b) => posted.push(b as SessionCreate));
      }
    });
    await waitFor(() => expect(newv()).not.toBeNull());
    await within(newv()).findByText("我的助理");
    send("开一个独立任务");
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ kind: "conversation", agent_id: "main", task: true });
  });
});
