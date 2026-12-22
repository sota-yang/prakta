import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

const side = () => document.getElementById("side")!;
const tabs = () => document.getElementById("tabs")!;
const pane = () => document.getElementById("rp")!;
const mainPane = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

/** Waits until the shell (past the auth check) and the tree are on screen. */
async function booted() {
  await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
  await waitFor(() => expect(side().textContent).toContain("总览"));
}

describe("answering an ask anywhere updates every place", () => {
  test("answered on the overview, the open conversation shows it done without refetching", async () => {
    const r = renderApp("#/s/cs-group");
    cleanup = r.cleanup;
    await booted();
    // The conversation has the ask open.
    const conv = await within(mainPane()).findByText("合并 PR #41 并部署？");
    expect(conv.closest(".ask")).not.toHaveClass("done");
    // Go to the overview tab and answer there.
    fireEvent.click(within(tabs()).getByText("总览"));
    const item = (await screen.findAllByText("合并 PR #41 并部署？"))[0]!.closest(".item") as HTMLElement;
    fireEvent.click(within(item).getByRole("button", { name: /合并并部署/ }));
    // The overview shows the dashed "gone" line.
    expect(await screen.findByText("修 502", { selector: ".item.gone span" })).toBeInTheDocument();
    // Back in the conversation (cache only: staleTime is infinite), the card is done.
    fireEvent.click(within(tabs()).getByText("群「relaydesk 用户群」"));
    await waitFor(() => {
      const done = mainPane().querySelector(".ask.done");
      expect(done).not.toBeNull();
      expect(done!.textContent).toContain("合并并部署");
    });
    // And the main DM's mini card for the same ask is done as well.
    fireEvent.click(within(side()).getByText("我的助理"));
    await waitFor(() => expect(mainPane().querySelector(".ask.done")?.textContent).toContain("合并并部署"));
  });

  test("answered in a worker session, the overview drops it from 等你", async () => {
    const r = renderApp("#/s/w502");
    cleanup = r.cleanup;
    await booted();
    const card = (await within(mainPane()).findByText("合并 PR #41 并部署？")).closest(".ask") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "合并并部署" }));
    await waitFor(() => expect(mainPane().querySelector(".ask.done")).not.toBeNull());
    fireEvent.click(within(tabs()).getByText("总览"));
    await screen.findByText("这样回客户甲？");
    expect(screen.queryByText("合并 PR #41 并部署？", { selector: ".q2" })).not.toBeInTheDocument();
  });
});

describe("tabs, split and the right pane", () => {
  test("a worker session opens the pane on 改动 at desktop width; closing it is remembered", async () => {
    const r = renderApp("#/s/w502", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    expect(await within(pane()).findByText("relay/forward.py")).toBeInTheDocument();
    expect(within(pane()).getByRole("button", { name: "改动" })).toHaveClass("on");
    fireEvent.click(within(pane()).getByRole("button", { name: "文件" }));
    expect(await within(pane()).findByText("forward.py")).toBeInTheDocument();
    // "I closed it": the next worker does not reopen it.
    fireEvent.click(within(pane()).getByLabelText("关闭"));
    expect(pane().childElementCount).toBe(0);
    // The branch row under its project (the agent that started it lists it too).
    fireEvent.click(
      within(side())
        .getAllByText("skeleton")
        .map((e) => e.closest(".br"))
        .find((e): e is HTMLElement => !!e)!,
    );
    await within(mainPane()).findByText(/先把 noeta 的接口挂进来/);
    expect(pane().childElementCount).toBe(0);
  });

  test("below 1180 px a worker session leaves the pane closed", async () => {
    const r = renderApp("#/s/w502", { width: 1100 });
    cleanup = r.cleanup;
    await booted();
    await within(mainPane()).findByText("合并 PR #41 并部署？");
    expect(pane().childElementCount).toBe(0);
  });

  test("an agent-to-agent chip opens a split at >= 1100 px and closes the pane below 1560 px", async () => {
    const r = renderApp("#/s/main", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    const chip = (await within(mainPane()).findAllByText("skeleton"))[0]!.closest("button")!;
    fireEvent.click(chip);
    const split = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('[data-pane="split"]');
      expect(el).not.toBeNull();
      return el!;
    });
    expect(await within(split).findByText(/先把 noeta 的接口挂进来/)).toBeInTheDocument();
    expect(pane().childElementCount).toBe(0);
    fireEvent.click(within(split).getByLabelText("关闭"));
    expect(document.querySelector('[data-pane="split"]')).toBeNull();
  });

  test("below 1100 px the chip opens the session as a tab instead", async () => {
    const r = renderApp("#/s/main", { width: 1000 });
    cleanup = r.cleanup;
    await booted();
    const chip = (await within(mainPane()).findAllByText("skeleton"))[0]!.closest("button")!;
    fireEvent.click(chip);
    await waitFor(() => expect(window.location.hash).toBe("#/s/wrewrite"));
    expect(document.querySelector('[data-pane="split"]')).toBeNull();
    expect(within(tabs()).getByText("skeleton")).toBeInTheDocument();
  });

  test("closing the active tab activates its neighbour; the hash follows", async () => {
    const r = renderApp("#/s/w502", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    await within(mainPane()).findByText("合并 PR #41 并部署？");
    fireEvent.click(within(side()).getByText("我的助理"));
    await waitFor(() => expect(window.location.hash).toBe("#/s/main"));
    fireEvent.click(within(tabs()).getByLabelText("关闭 我的助理"));
    await waitFor(() => expect(window.location.hash).toBe("#/s/w502"));
  });

  test("a direct link to an agent's files opens its pane once the tree loads", async () => {
    const r = renderApp("#/s/dm-cs?pane=afiles", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(pane().querySelector(".rtabs")).not.toBeNull());
    expect(await within(pane()).findByText("SOUL.md")).toBeInTheDocument();
  });

  test("non-session tabs close the pane; home hides it", async () => {
    const r = renderApp("#/s/w502", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    expect(await within(pane()).findByText("relay/forward.py")).toBeInTheDocument();
    fireEvent.click(within(tabs()).getByText("总览"));
    await waitFor(() => expect(pane().childElementCount).toBe(0));
    // Back to the worker: the pane follows the session again.
    fireEvent.click(within(side()).getAllByText("fix-502")[0]!);
    await waitFor(() => expect(pane().querySelector(".rtabs")).not.toBeNull());
  });

  test("an agent's direct chat leaves the pane closed; the toggle opens its files", async () => {
    const r = renderApp("#/", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    fireEvent.click(await within(side()).findByText("relaydesk 客服"));
    expect(await within(mainPane()).findByText("当前事项")).toBeInTheDocument();
    expect(pane().childElementCount).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "右边栏" }));
    expect(await within(pane()).findByText("SOUL.md")).toBeInTheDocument();
    expect(within(pane()).queryByText("动态")).toBeNull();
  });
});

describe("new-session composer", () => {
  test("default target is the assistant: the text starts a fresh task conversation", async () => {
    const r = renderApp("#/new");
    cleanup = r.cleanup;
    await booted();
    const box = await screen.findByPlaceholderText("输入要做的事，例如：在额度页加一行，显示下次重置时间");
    fireEvent.change(box, { target: { value: "帮我看下今天的 PR" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/s\/n/));
    expect(await within(mainPane()).findByText("帮我看下今天的 PR")).toBeInTheDocument();
  });

  test("a worker needs a project; with one it starts a worker session on a new branch", async () => {
    const r = renderApp("#/new");
    cleanup = r.cleanup;
    await booted();
    const newv = document.querySelector<HTMLElement>(".newv")!;
    fireEvent.click(await within(newv).findByRole("button", { name: /我的助理/ }));
    fireEvent.click(within(await waitFor(() => document.querySelector<HTMLElement>(".menu")!)).getByText("Codex"));
    // Picking a worker opens the project menu; dismiss it and try to send.
    await act(async () => {
      await new Promise((res) => requestAnimationFrame(() => res(null)));
    });
    fireEvent.keyDown(document, { key: "Escape" });
    const box = screen.getByPlaceholderText("输入要做的事，例如：在额度页加一行，显示下次重置时间");
    fireEvent.change(box, { target: { value: "看一遍 fix-502" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText("请先选择项目")).toBeInTheDocument();
    // Choose the project, switch on 只看不改, then send.
    fireEvent.click(screen.getByText("选择项目"));
    const menu = await waitFor(() => document.querySelector<HTMLElement>(".menu")!);
    fireEvent.click(within(menu).getByText("relaydesk"));
    expect(await within(newv).findByRole("button", { name: "分支" })).toHaveTextContent("新分支");
    fireEvent.click(within(newv).getByRole("button", { name: "只读" }));
    fireEvent.change(box, { target: { value: "看一遍 fix-502" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/s\/n/));
    const id = window.location.hash.slice(4);
    const created = r.world.db.sessions.get(id)!;
    expect(created.actor.id).toBe("codex");
    expect(created.place.project_id).toBe("relaydesk");
    expect(created.read_only).toBe(true);
    expect(within(tabs()).queryByText("新建对话 新的")).not.toBeInTheDocument();
  });
});

describe("palette search hits", () => {
  const hit = (title: string, action: string) => ({ id: title, title, action });
  const results = {
    query: "zz",
    groups: [
      { kind: "ask", label: "待处理", items: [hit("问：回客户甲", "ask:ajia")] },
      { kind: "session", label: "会话", items: [hit("会话：502", "session:w502")] },
      { kind: "agent", label: "Agent", items: [hit("客服", "agent:cs"), hit("没有对话的", "agent:nobody")] },
      { kind: "worker", label: "工人", items: [hit("工人：Claude Code", "worker:cc"), hit("没插件的工人", "worker:bare")] },
      { kind: "plugin", label: "插件", items: [hit("插件：Telegram", "plugin:tg")] },
      { kind: "market", label: "插件市场", items: [hit("市场：Slack", "market:m-slack")] },
      { kind: "settings", label: "设置", items: [hit("设置：外观", "settings:appearance")] },
      { kind: "action", label: "操作", items: [hit("去总览", "open-overview"), hit("不知道的", "open-nowhere")] },
    ],
  };

  async function pick(title: string) {
    if (!document.querySelector(".pal")) fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const input = await screen.findByPlaceholderText("找对话、分支、Bot");
    fireEvent.change(input, { target: { value: "zz" } });
    fireEvent.click(await screen.findByText(title, { selector: ".pal .nm" }));
    await waitFor(() => expect(document.querySelector(".pal")).toBeNull());
  }

  test("every hit kind the server returns opens its destination; hits without one are left out", async () => {
    // Start away from the overview so the ask is not in any cached list.
    const r = renderApp("#/set?palette=zz");
    cleanup = r.cleanup;
    r.server.use(http.get("*/api/search", () => HttpResponse.json(results)));
    await booted();
    await screen.findByText("会话：502", { selector: ".pal .nm" });
    for (const gone of ["没有对话的", "没插件的工人", "不知道的"]) {
      expect(screen.queryByText(gone, { selector: ".pal .nm" })).not.toBeInTheDocument();
    }

    await pick("问：回客户甲");
    await waitFor(() => expect(window.location.hash).toBe("#/s/work-jia"));
    await pick("会话：502");
    await waitFor(() => expect(window.location.hash).toBe("#/s/w502"));
    await pick("客服");
    await waitFor(() => expect(window.location.hash).toBe("#/s/dm-cs"));
    await pick("工人：Claude Code");
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=mine&id=cc"));
    expect(await within(mainPane()).findByRole("heading", { name: /Claude Code/ })).toBeInTheDocument();
    await pick("插件：Telegram");
    expect(await within(mainPane()).findByRole("heading", { name: /Telegram 机器人/ })).toBeInTheDocument();
    await pick("市场：Slack");
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=market&id=m-slack"));
    expect(await within(mainPane()).findByRole("heading", { name: "Slack" })).toBeInTheDocument();
    expect(within(mainPane()).getByRole("button", { name: "安装" })).toBeInTheDocument();
    await pick("设置：外观");
    await waitFor(() => expect(window.location.hash).toBe("#/set?page=look"));
    await pick("去总览");
    await waitFor(() => expect(window.location.hash).toBe("#/"));
  });
});

describe("palette identity", () => {
  test("two conversations with the same title are both listed", async () => {
    const r = renderApp("#/set?palette=zz");
    cleanup = r.cleanup;
    const same = (id: string) => ({ id, title: "同名对话", action: `session:${id}` });
    r.server.use(
      http.get("*/api/search", () =>
        HttpResponse.json({ query: "zz", groups: [{ kind: "session", label: "会话", items: [same("w502"), same("a1")] }] }),
      ),
    );
    await booted();
    await waitFor(() => expect(screen.getAllByText("同名对话", { selector: ".pal .nm" })).toHaveLength(2));
  });

  test("a server hit for a destination the palette already lists shows once", async () => {
    const r = renderApp("#/set?palette=设置");
    cleanup = r.cleanup;
    r.server.use(
      http.get("*/api/search", ({ request }) => {
        const q = new URL(request.url).searchParams.get("q") ?? "";
        return HttpResponse.json({
          query: q,
          groups: q.includes("fix")
            ? [{ kind: "session", label: "会话", items: [{ id: "w502", title: "fix-502 那次", action: "session:w502" }] }]
            : [{ kind: "action", label: "操作", items: [{ id: "s", title: "设置", action: "open-settings" }] }],
        });
      }),
    );
    await booted();
    const rows = (name: RegExp | string) => screen.queryAllByText(name, { selector: ".pal .nm" });
    await waitFor(() => expect(rows("设置")).toHaveLength(1));

    const input = screen.getByPlaceholderText("找对话、分支、Bot");
    fireEvent.change(input, { target: { value: "fix-502" } });
    await waitFor(() => expect(rows(/fix-502/).length).toBeGreaterThan(0));
    // The local branch row for w502 matches too, so the server's copy is dropped.
    await waitFor(() => expect(rows("fix-502 那次")).toHaveLength(0));
  });
});

describe("a right-pane tab opened in the centre", () => {
  test("p: route renders the pane tab content with a centre tab", async () => {
    const r = renderApp("#/p:wt:w502:files", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await waitFor(() => expect(within(main).getByText("forward.py")).toBeInTheDocument());
    expect(within(tabs()).getByText(/文件 · w502/)).toBeInTheDocument();
  });
});

describe("tab persistence", () => {
  test("open tabs are saved and restored on a later load", async () => {
    const r = renderApp("#/s/w502", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    fireEvent.click(within(side()).getByText("我的助理"));
    await waitFor(() => expect(window.location.hash).toBe("#/s/main"));
    const saved = JSON.parse(localStorage.getItem("prakta-tabs") ?? "{}") as { tabs?: string[]; active?: string };
    expect(saved.tabs).toEqual(expect.arrayContaining(["home", "s:w502", "s:main"]));
    expect(saved.active).toBe("s:main");
    r.cleanup();
    cleanup = undefined;
    // A fresh load on the bare hash reopens the saved tabs with the active one.
    const again = renderApp("#/", { width: 1440 });
    cleanup = again.cleanup;
    await booted();
    expect([...tabs().querySelectorAll(".tab .tt")].map((e) => e.textContent)).toEqual(
      expect.arrayContaining(["总览", "fix-502", "我的助理"]),
    );
    expect(tabs().querySelector(".tab.on")).toHaveTextContent("我的助理");
    // A deep link still wins over the saved active tab.
    again.cleanup();
    cleanup = undefined;
    const deep = renderApp("#/usage", { width: 1440 });
    cleanup = deep.cleanup;
    await booted();
    expect(tabs().querySelector(".tab.on")).toHaveTextContent("用量");
  });
});
