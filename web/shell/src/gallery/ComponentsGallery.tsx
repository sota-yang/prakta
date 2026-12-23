// Dev-only component showcase: every presentational primitive and complex
// component on one page. Reached at gallery.html?components=1.
import "../styles/index.css";
import { useState } from "react";
import { ICONS, Icon, type IconName } from "../icons";
import { Aic, ColorDot, LogoMark, Pav } from "../components/Avatar";
import { StateGlyph } from "../components/StateGlyph";
import { Button, GhostButton, IconButton, Picker, Segmented, Toggle } from "../components/controls";
import { AskCard } from "../components/AskCard";
import { WorkBlock } from "../components/WorkBlock";
import { Composer } from "../components/Composer";
import { useMenu } from "../components/Menu";
import { Palette } from "../components/Palette";
import { Toast, useToast } from "../components/Toast";
import { TraceLanes } from "../components/Trace";
import { Markdown, FrontMatter } from "../components/Markdown";
import { CodeView, DiffView, BrowserPanel, RowsView } from "../components/panes";
import { DiffList, FileTree } from "../components/panes";
import { AgentFileTree, ChangeCard } from "../components/AgentFiles";
import { DiffLines } from "../components/DiffLines";
import { ModelButton } from "../components/ModelPicker";
import { ResultCard } from "../components/ResultCard";
import { RunRow } from "../components/RunRow";
import { ShellContext, type Shell } from "../app/shellContext";
import { workerDefault, workerSources, type ModelValue } from "../app/modelChoice";
import { Segmented as Seg } from "../components/controls";
import { actor } from "./fixtures/mapDemo";
import { example } from "../mock/examples";
import type { Ask, Diff, GeneralSettings, Preview, SessionTrace, Worker } from "../api/types";

const GALLERY_MD = [
  "**结论**：重试改成 *指数退避*，见 https://example.com/pr/41",
  "",
  "> 先查上游状态和最近 1 小时的错误日志",
  "",
  "| 检查 | 结果 |",
  "|-|-|",
  "| make check | 42 个全过 |",
  "| 部署 | 等你 |",
  "",
  "1. 改 `forward.py`",
  "   - 最多 3 次",
  "   - 1、2、4 秒",
  "2. 开 PR",
  "",
  "```python",
  "def backoff(n: int) -> float:",
  "    return 2 ** n  # 秒",
  "```",
].join("\n");

const A = {
  main: actor("main"), cs: actor("cs"), work: actor("work"), review: actor("review"),
  cc: actor("cc"), codex: actor("codex"), noeta: actor("noeta"), owner: actor("owner"),
};

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section style={{ margin: "24px 0", paddingBottom: 16, borderBottom: "1px solid var(--line)" }}>
      <h2 style={{ fontSize: 13, fontWeight: 600, color: "var(--fg2)", marginBottom: 12 }}>{title}</h2>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>{children}</div>
    </section>
  );
}

export function ComponentsGallery() {
  const [toggle, setToggle] = useState(true);
  const [seg, setSeg] = useState("lanes");
  const [draft, setDraft] = useState("");
  const [showPalette, setShowPalette] = useState(false);
  const [model, setModel] = useState<ModelValue | null>(null);
  const toast = useToast();
  const menu = useMenu();
  const ask = example<Ask>("getAsk", "a502")!;
  const trace = example<SessionTrace>("getSessionTrace")!.trace;
  const diff = example<Diff>("getSessionDiff", "w502")!;
  const workers = example<{ items: Worker[] }>("listWorkers")!.items;
  const preview = example<Preview>("getSessionPreview")!;

  // The model button is the one component here that reads the shell.
  const shell = { pro: false, menu: menu.open } as Partial<Shell> as Shell;
  return (
    <div className="body" style={{ maxWidth: 1200, margin: "0 auto", padding: "24px 28px 80px" }}>
      <h1 style={{ fontSize: 20, fontWeight: 600, marginBottom: 4 }}>Component gallery</h1>
      <p className="dim" style={{ marginBottom: 8 }}>
        Every ported component with the prototype class names. The full screens live at gallery.html.
      </p>

      <Section title="Icons (47)">
        {Object.keys(ICONS).map((name) => (
          <span key={name} title={name} style={{ display: "inline-grid", placeItems: "center", width: 34, height: 34, borderRadius: 8, border: "1px solid var(--line)" }}>
            <Icon name={name as IconName} />
          </span>
        ))}
      </Section>

      <Section title="Identity marks">
        <Aic actor={A.main} />
        <Aic actor={A.cs} />
        <Aic actor={A.work} />
        <Aic actor={A.review} />
        <Aic actor={A.cc} />
        <Aic actor={A.codex} />
        <Aic actor={A.noeta} />
        <Aic actor={A.owner} />
        <Aic actor={A.cs} size="sm" />
        <Aic actor={A.cc} size="xs" />
        <Pav name="@user1" />
        <LogoMark />
        {[115, 190, 215, 245, 268, 290, 325, 350].map((h) => (
          <ColorDot key={h} hue={h} />
        ))}
      </Section>

      <Section title="State glyphs">
        {(["wait", "run", "idle", "done", "err", "upd"] as const).map((s) => (
          <span key={s} style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
            <StateGlyph state={s} /> {s}
          </span>
        ))}
      </Section>

      <Section title="Buttons / controls">
        <Button>Default</Button>
        <Button variant="pri">Primary</Button>
        <Button variant="quiet">Quiet</Button>
        <Button size="sm">Small</Button>
        <Button disabled>Disabled</Button>
        <IconButton icon="plus" label="add" />
        <GhostButton icon="trace">Ghost</GhostButton>
        <Picker selected>Picker</Picker>
        <Toggle on={toggle} onChange={setToggle} />
        <Segmented
          value={seg}
          onChange={setSeg}
          options={[
            { value: "lanes", label: "按人分线" },
            { value: "raw", label: "原始记录" },
          ]}
        />
        <Button
          onClick={(e) =>
            menu.open(e.currentTarget, [
              { group: "Menu group" },
              { label: "Item one", checked: true, onPick: () => toast.toast("one") },
              { label: "Item two", right: "⌘K", onPick: () => toast.toast("two") },
            ])
          }
        >
          Open menu
        </Button>
        <Button onClick={() => setShowPalette(true)}>Open palette</Button>
        <Button onClick={() => toast.toast("Toast message")}>Toast</Button>
        {menu.menu}
        <Toast message={toast.message} />
        {showPalette ? (
          <Palette
            initialQuery=""
            onClose={() => setShowPalette(false)}
            items={[
              { group: "等你", icon: <StateGlyph state="wait" />, label: "修 502", hay: "502", top: true, onPick: () => {} },
              { group: "Bot", icon: <Aic actor={A.cs} size="sm" />, label: "relaydesk 客服", hay: "cs", top: true, onPick: () => {} },
            ]}
          />
        ) : null}
      </Section>

      <Section title="Ask card">
        <div style={{ width: 560 }}>
          <AskCard ask={ask} mode="card" onAnswer={() => toast.toast("answer")} />
        </div>
        <div style={{ width: 420 }}>
          <AskCard ask={{ ...ask, state: "answered", answer: { kind: "option", option_index: 0 } }} />
        </div>
      </Section>

      <Section title="Work block">
        <div style={{ width: 520 }}>
          <WorkBlock
            blockKey="demo-1"
            duration="6 分钟"
            open={false}
            onToggle={() => {}}
            steps={[
              { name: "Read", arg: "relay/forward.py", status: "completed", result: "214 行" },
              { name: "Bash", arg: "make check", status: "completed", result: "42 passed" },
            ]}
          />
          <WorkBlock
            blockKey="demo-2"
            live
            open
            onToggle={() => {}}
            now="Edit relay/config.py"
            steps={[{ name: "Edit", arg: "relay/config.py +2 −2", status: "running" }]}
          />
        </div>
      </Section>

      <Section title="Composer">
        <div style={{ width: 720 }}>
          <Composer value={draft} onChange={setDraft} onSend={(t) => toast.toast(t)} placeholder="给 我的助理 发消息…" />
        </div>
      </Section>

      <Section title="Markdown / front matter">
        <div className="md" style={{ maxWidth: 520 }}>
          <FrontMatter text={"name: write-documents\ndescription: 写报告时用"} />
          <Markdown text={"## 要点\n- 结论先行\n- 一段一件事\n\n代码 `inline` 也支持。"} />
        </div>
        <div className="b agent" style={{ maxWidth: 560 }}>
          <Markdown text={GALLERY_MD} />
        </div>
      </Section>

      <Section title="Work in progress / result">
        <div className="runs" style={{ width: 520 }}>
          <RunRow state="run" actor={A.cc} title="修 502" now="make check" onClick={() => {}} />
          <RunRow state="wait" actor={A.codex} title="评审 fix-502" now="等你确认" onClick={() => {}} />
        </div>
        <div style={{ width: 560 }}>
          <ResultCard
            notes={[
              { path: "relay/forward.py", why: "失败后先等一会儿再试，最多 3 次" },
              { path: "relay/config.py", why: "上游超时从 30 秒放宽到 60 秒" },
              { path: "tests/test_forward_retry.py", why: "" },
            ]}
            changes={{ added: "+38", removed: "−9" }}
            onOpen={() => {}}
            onPreview={() => {}}
          />
        </div>
      </Section>

      <Section title="Model picker">
        <ShellContext.Provider value={shell}>
          <ModelButton
            sources={workerSources(workers)}
            value={model ?? workerDefault(workers[0])}
            tiers={example<GeneralSettings>("getGeneralSettings")!.quick_tiers ?? []}
            onChange={setModel}
          />
        </ShellContext.Provider>
      </Section>

      <Section title="Trace lanes">
        <div style={{ width: "100%" }}>
          <TraceLanes trace={trace} />
        </div>
      </Section>

      <Section title="Diff / code / terminal / browser / PR">
        <div style={{ width: "100%", display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
          <DiffView files={diff.files.slice(0, 1)} />
          <DiffLines file={diff.files[1]!} onLine={() => {}} />
          <CodeView
            lines={[
              [1, "async def forward(req, upstream):", false],
              [2, "    cfg = load_config()", false],
              [86, "    return await upstream.send(req, timeout=cfg.upstream_timeout)", true],
            ]}
          />
          <BrowserPanel preview={preview} />
          <RowsView
            shape={{
              type: "rows",
              title: "#41 转发层重试改成退避",
              rows: [
                { text: "状态", aside: "开着", href: "https://example.com/pull/41" },
                { text: "make check", sub: "CI", aside: "过了" },
              ],
            }}
            onHref={() => {}}
          />
          <div>
            <DiffList
              files={diff.files.map((f) => ({ path: f.path, additions: f.added ?? 0, deletions: f.removed ?? 0 }))}
              onOpenFile={() => {}}
              onOpenAll={() => {}}
            />
            <FileTree
              root="~/worktrees/relaydesk-fb96/fix-502"
              nodes={[
                {
                  name: "relay",
                  path: "relay",
                  is_dir: true,
                  children: [{ name: "forward.py", path: "relay/forward.py", is_dir: false, mark: "modified" }],
                },
              ]}
              onOpenFile={() => {}}
            />
          </div>
        </div>
      </Section>

      <Section title="Agent files">
        <div style={{ width: 300 }}>
          <AgentFileTree
            selectedId="agent"
            nodes={[
              { id: "owner", kind: "file", path: "USER.md", note: "所有助手共用", depth: 0 },
              { id: "dir", path: "agents/cs/", kind: "dir", depth: 0 },
              { id: "agent", kind: "file", path: "SOUL.md", note: "昨天改过", depth: 1 },
              { id: "index", kind: "file", path: "MEMORY.md", note: "12 条", depth: 2 },
            ]}
          />
        </div>
        <div style={{ width: 520 }}>
          <ChangeCard title="评审 11:04 加了一行" line="客户报错，先查上游状态。" />
        </div>
      </Section>

      <div style={{ height: 40 }} />
      <Seg value={seg} onChange={setSeg} options={[{ value: "a", label: "a" }, { value: "b", label: "b" }]} />
    </div>
  );
}
