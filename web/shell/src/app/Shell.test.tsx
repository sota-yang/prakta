import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

const side = () => screen.getByRole("complementary", { name: "侧栏" });
const tabs = () => document.getElementById("tabs")!;
const pane = () => document.getElementById("rp")!;
const mainPane = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

/** Waits until the shell (past the auth check) and the tree are on screen. */
async function booted() {
  await waitFor(() => expect(within(side()).getByText("我的助理")).toBeInTheDocument());
}

describe("answering an ask anywhere updates every place", () => {
  test("answered on home, the open conversation shows it answered without refetching", async () => {
    const r = renderApp("#/s/cs-group?mode=pro");
    cleanup = r.cleanup;
    await booted();
    // The conversation has the ask open over its composer.
    await within(mainPane()).findByRole("region", { name: "需要你决定：合并 PR #41 并部署？" });
    fireEvent.click(within(tabs()).getByText("新对话"));
    const card = await within(mainPane()).findByRole("region", { name: "需要你决定：合并 PR #41 并部署？" });
    fireEvent.click(within(card).getByRole("button", { name: "合并并部署" }));
    await waitFor(() => expect(within(mainPane()).queryByRole("region", { name: /合并 PR #41/ })).toBeNull());
    expect(await screen.findByText("已回答：合并并部署")).toBeInTheDocument();
    // Back in the conversation (cache only: staleTime is infinite), the answer is on record.
    fireEvent.click(within(tabs()).getByText("群「relaydesk 用户群」"));
    await waitFor(() => expect(mainPane().querySelector(".answered")?.textContent).toContain("合并并部署"));
    // And the owner's own conversation, which only points at the ask, shows it answered as well.
    fireEvent.click(within(side()).getByText("我的助理"));
    await waitFor(() => expect(mainPane().querySelector(".answered")?.textContent).toContain("合并并部署"));
  });

  test("answered in a coding conversation, home no longer asks", async () => {
    const r = renderApp("#/s/w502");
    cleanup = r.cleanup;
    await booted();
    const card = await within(mainPane()).findByRole("region", { name: /合并 PR #41/ });
    fireEvent.click(within(card).getByRole("button", { name: "合并并部署" }));
    await waitFor(() => expect(mainPane().querySelector(".answered")).not.toBeNull());
    fireEvent.click(within(side()).getByRole("button", { name: "新对话" }));
    await within(mainPane()).findByText("这样回客户甲？");
    expect(within(mainPane()).queryByRole("region", { name: /合并 PR #41/ })).toBeNull();
  });
});

describe("the side panel", () => {
  test("opens only when asked, and each conversation keeps its own", async () => {
    const r = renderApp("#/s/w502", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    await within(mainPane()).findByRole("region", { name: /合并 PR #41/ });
    expect(pane().childElementCount).toBe(0);
    fireEvent.click(within(mainPane()).getByRole("button", { name: /^改动/ }));
    expect(await within(pane()).findByText("relay/forward.py")).toBeInTheDocument();
    fireEvent.click(within(pane()).getByRole("tab", { name: "文件" }));
    expect(await within(pane()).findByText("forward.py")).toBeInTheDocument();
    // Another conversation has its own, still closed.
    fireEvent.click(within(side()).getByText("搭新服务的骨架"));
    await within(mainPane()).findByRole("heading", { name: "搭新服务的骨架" });
    expect(pane().childElementCount).toBe(0);
    // Coming back finds it as it was left.
    window.location.hash = "#/s/w502";
    expect(await within(pane()).findByText("forward.py")).toBeInTheDocument();
    fireEvent.click(within(pane()).getByLabelText("关闭面板"));
    expect(pane().childElementCount).toBe(0);
  });

  test("a result card's file opens the changes at that file", async () => {
    const r = renderApp("#/s/w502", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    fireEvent.click(await within(mainPane()).findByRole("button", { name: /上游超时从 30 秒放宽到 60 秒/ }));
    const file = await waitFor(() => {
      const open = [...pane().querySelectorAll(".changefile.open")];
      expect(open).toHaveLength(1);
      return open[0]!;
    });
    expect(file).toHaveTextContent("relay/config.py");
  });

  test("simple mode offers what helps judge the work; pro mode adds the tools", async () => {
    const r = renderApp("#/s/w502?pane=changes", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    const names = () => within(pane()).getAllByRole("tab").map((t) => t.textContent);
    await waitFor(() => expect(names()).toEqual(["改动", "预览", "文件"]));
    fireEvent.click(within(screen.getByRole("group", { name: "界面模式" })).getByRole("button", { name: "专业" }));
    await waitFor(() => expect(names()).toEqual(expect.arrayContaining(["终端", "PR", "过程"])));
  });

  test("where the panel would cover the conversation, coming back does not reopen it", async () => {
    const r = renderApp("#/s/w502?pane=changes", { width: 1100 });
    cleanup = r.cleanup;
    await booted();
    expect(await within(pane()).findByText("relay/forward.py")).toBeInTheDocument();
    fireEvent.click(within(side()).getByText("我的助理"));
    await waitFor(() => expect(pane().childElementCount).toBe(0));
    window.location.hash = "#/s/w502";
    await within(mainPane()).findByRole("region", { name: /合并 PR #41/ });
    expect(pane().childElementCount).toBe(0);
  });

  test("home has none; an assistant's direct link opens its files", async () => {
    const r = renderApp("#/", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    expect(screen.queryByRole("button", { name: "右侧面板" })).toBeNull();
    window.location.hash = "#/s/dm-cs?pane=afiles";
    expect(await within(pane()).findByText("SOUL.md")).toBeInTheDocument();
  });
});

describe("tabs and split (pro mode)", () => {
  test("simple mode has no tabs and shows one view at a time", async () => {
    const r = renderApp("#/s/w502");
    cleanup = r.cleanup;
    await booted();
    expect(tabs()).toBeNull();
    fireEvent.click(within(side()).getByText("我的助理"));
    await waitFor(() => expect(window.location.hash).toBe("#/s/main"));
    fireEvent.click(within(screen.getByRole("group", { name: "界面模式" })).getByRole("button", { name: "专业" }));
    await waitFor(() => expect(tabs()).not.toBeNull());
    expect(within(tabs()).getByText("我的助理")).toBeInTheDocument();
    expect(within(tabs()).queryByText("修上游超时引起的 502")).toBeNull();
  });

  test("the mode is saved as the owner's setting", async () => {
    const r = renderApp("#/");
    cleanup = r.cleanup;
    await booted();
    const saved: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT" && request.url.endsWith("/settings/appearance")) void request.clone().json().then((b) => saved.push(b));
    });
    fireEvent.click(within(screen.getByRole("group", { name: "界面模式" })).getByRole("button", { name: "专业" }));
    await waitFor(() => expect(saved).toEqual([{ mode: "pro" }]));
  });

  test("an agent-to-agent chip opens a split at >= 1100 px", async () => {
    const r = renderApp("#/s/main?mode=pro", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    const chip = await within(mainPane()).findByRole("button", { name: /搭新服务的骨架/ });
    fireEvent.click(chip);
    const split = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('[data-pane="split"]');
      expect(el).not.toBeNull();
      return el!;
    });
    expect(await within(split).findByText(/在 prakta 新开 skeleton 分支/)).toBeInTheDocument();
    fireEvent.click(within(split).getByLabelText("关闭"));
    expect(document.querySelector('[data-pane="split"]')).toBeNull();
  });

  test("below 1100 px the chip opens the conversation instead", async () => {
    const r = renderApp("#/s/main?mode=pro", { width: 1000 });
    cleanup = r.cleanup;
    await booted();
    fireEvent.click(await within(mainPane()).findByRole("button", { name: /搭新服务的骨架/ }));
    await waitFor(() => expect(window.location.hash).toBe("#/w/prakta/skeleton?session=wrewrite"));
    expect(document.querySelector('[data-pane="split"]')).toBeNull();
    expect(within(tabs()).getByText("搭新服务的骨架")).toBeInTheDocument();
  });

  test("closing the active tab activates its neighbour; the hash follows", async () => {
    const r = renderApp("#/s/w502?mode=pro", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    await within(mainPane()).findByRole("region", { name: /合并 PR #41/ });
    fireEvent.click(within(side()).getByText("我的助理"));
    await waitFor(() => expect(window.location.hash).toBe("#/s/main"));
    fireEvent.click(within(tabs()).getByLabelText("关闭 我的助理"));
    await waitFor(() => expect(window.location.hash).toBe("#/s/w502"));
  });
});

describe("the sidebar", () => {
  test("a coding task opens its workspace; folding the sidebar away leaves a way back", async () => {
    const r = renderApp("#/", { width: 1440 });
    cleanup = r.cleanup;
    await booted();
    fireEvent.click(within(side()).getByText("搭新服务的骨架"));
    await waitFor(() => expect(window.location.hash).toBe("#/w/prakta/skeleton"));
    fireEvent.click(within(side()).getByRole("button", { name: "收起侧栏" }));
    fireEvent.click(await screen.findByRole("button", { name: "展开侧栏" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "展开侧栏" })).toBeNull());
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
      { kind: "action", label: "操作", items: [hit("去首页", "open-overview"), hit("不知道的", "open-nowhere")] },
    ],
  };

  async function pick(title: string) {
    if (!document.querySelector(".pal")) fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const input = await screen.findByPlaceholderText("找对话、项目、助手");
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
    await waitFor(() => expect(window.location.hash).toBe("#/w/relaydesk/fix-502?session=w502"));
    await pick("客服");
    await waitFor(() => expect(window.location.hash).toBe("#/s/dm-cs"));
    await pick("工人：Claude Code");
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=mine&id=cc"));
    expect(await within(mainPane()).findByRole("heading", { name: /Claude Code/ })).toBeInTheDocument();
    await pick("插件：Telegram");
    expect(await within(mainPane()).findByRole("heading", { name: /Telegram/ })).toBeInTheDocument();
    await pick("市场：Slack");
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=market&id=m-slack"));
    expect(await within(mainPane()).findByRole("heading", { name: "Slack" })).toBeInTheDocument();
    expect(within(mainPane()).getByRole("button", { name: "连接" })).toBeInTheDocument();
    await pick("设置：外观");
    await waitFor(() => expect(window.location.hash).toBe("#/set?page=look"));
    await pick("去首页");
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
          groups: q.includes("502")
            ? [{ kind: "session", label: "会话", items: [{ id: "w502", title: "502 那次", action: "session:w502" }] }]
            : [{ kind: "action", label: "操作", items: [{ id: "s", title: "设置", action: "open-settings" }] }],
        });
      }),
    );
    await booted();
    const rows = (name: RegExp | string) => screen.queryAllByText(name, { selector: ".pal .nm" });
    await waitFor(() => expect(rows("设置")).toHaveLength(1));

    const input = screen.getByPlaceholderText("找对话、项目、助手");
    fireEvent.change(input, { target: { value: "502" } });
    await waitFor(() => expect(rows("修上游超时引起的 502")).toHaveLength(1));
    // The local branch row for w502 matches too, so the server's copy is dropped.
    await waitFor(() => expect(rows("502 那次")).toHaveLength(0));
  });
});

describe("a right-pane tab opened in the centre", () => {
  test("p: route renders the pane tab content with a centre tab", async () => {
    const r = renderApp("#/p:wt:w502:files?mode=pro", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await waitFor(() => expect(within(main).getByText("forward.py")).toBeInTheDocument());
    expect(within(tabs()).getByText(/文件 · w502/)).toBeInTheDocument();
  });
});

describe("tab persistence", () => {
  test("open tabs are saved and restored on a later load", async () => {
    const r = renderApp("#/s/w502?mode=pro", { width: 1440 });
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
    const again = renderApp("#/?mode=pro", { width: 1440 });
    cleanup = again.cleanup;
    await booted();
    expect([...tabs().querySelectorAll(".tab .tt")].map((e) => e.textContent)).toEqual(
      expect.arrayContaining(["新对话", "修上游超时引起的 502", "我的助理"]),
    );
    expect(tabs().querySelector(".tab.on")).toHaveTextContent("我的助理");
    // A deep link still wins over the saved active tab.
    again.cleanup();
    cleanup = undefined;
    const deep = renderApp("#/usage?mode=pro", { width: 1440 });
    cleanup = deep.cleanup;
    await booted();
    expect(tabs().querySelector(".tab.on")).toHaveTextContent("用量");
  });
});
