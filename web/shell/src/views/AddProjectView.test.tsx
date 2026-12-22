import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import { renderApp } from "../test/renderApp";
import { parseTarget } from "./AddProjectView";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;
const side = () => document.querySelector<HTMLElement>("#side")!;

async function openAddProject() {
  const r = renderApp("#/");
  cleanup = r.cleanup;
  const plus = await screen.findByRole("button", { name: "添加项目" });
  fireEvent.click(plus);
  await within(main()).findByRole("heading", { name: "添加项目" });
  return r;
}

describe("add a project from the web", () => {
  test("a path is added in place, shows in the tree and opens the New view on it", async () => {
    const r = await openAddProject();
    const posted: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/projects") {
        void request.clone().json().then((b) => posted.push(b));
      }
    });
    const input = within(main()).getByLabelText("项目的路径、git 地址或名字");
    fireEvent.change(input, { target: { value: "~/code/new-one" } });
    expect(main().textContent).toContain("添加 ~/code/new-one（原地使用）");
    fireEvent.click(within(main()).getByRole("button", { name: "添加" }));
    await waitFor(() => expect(within(side()).getByText("new-one")).toBeInTheDocument());
    expect(posted[0]).toEqual({ id: "new-one", path: "~/code/new-one", machine_id: "dev" });
    // Straight on to a worker in the new project.
    expect(await within(main()).findByRole("button", { name: "分支" })).toHaveTextContent("新分支");
    expect(within(main()).getByText("new-one", { selector: ".newv .mono" })).toBeInTheDocument();
  });

  test("a refusal shows inline in Chinese and keeps the input", async () => {
    await openAddProject();
    const input = within(main()).getByLabelText("项目的路径、git 地址或名字");
    fireEvent.change(input, { target: { value: "~/tmp/not-a-repo" } });
    fireEvent.click(within(main()).getByRole("button", { name: "添加" }));
    const alert = await within(main()).findByRole("alert");
    expect(alert.textContent).toContain("这个目录不是 git 仓库");
    expect((input as HTMLInputElement).value).toBe("~/tmp/not-a-repo");
  });

  test("repositories found on the machine can be ticked and added", async () => {
    await openAddProject();
    await within(main()).findByText("quota-bot");
    expect(main().textContent).toContain("开发机 上找到的仓库");
    fireEvent.click(within(main()).getAllByRole("checkbox")[0]!);
    fireEvent.click(within(main()).getByRole("button", { name: "加上勾的 1 个" }));
    await waitFor(() => expect(within(side()).getByText("quota-bot")).toBeInTheDocument());
    expect(main().textContent).toContain("已添加：quota-bot");
  });

  test("the assistant is still one click away", async () => {
    await openAddProject();
    fireEvent.click(within(main()).getByRole("button", { name: "或交给我的助理" }));
    await waitFor(() => expect(screen.getByDisplayValue("添加项目：")).toBeInTheDocument());
  });
});

describe("parseTarget", () => {
  test("tells a path, a git URL and a new name apart", () => {
    expect(parseTarget("git@github.com:me/relay.git")).toMatchObject({ kind: "clone", name: "relay", body: { remote_url: "git@github.com:me/relay.git" } });
    expect(parseTarget("https://github.com/me/site")).toMatchObject({ kind: "clone", name: "site" });
    expect(parseTarget("/srv/app/")).toMatchObject({ kind: "path", name: "app", body: { path: "/srv/app/" } });
    expect(parseTarget("fresh-idea")).toMatchObject({ kind: "new", body: { id: "fresh-idea" } });
    expect(parseTarget("two words")).toMatchObject({ kind: "bad" });
    expect(parseTarget("  ")).toBeNull();
  });
});
