import { useState } from "react";
import { useRewordBot, useTryBot, type Said } from "../api/bots";
import { useUpdateAgent } from "../api/queries";
import type { Agent } from "../api/types";
import { Composer } from "../conversation/Composer";
import { PaneHead } from "../frame/Page";
import { useShell } from "../frame/shell";
import { Button, Segmented } from "../ui/controls";
import { Markdown } from "../ui/Markdown";
import { readSections, type SoulSection } from "./soulSections";

/** A change the Bot worked out, to take or leave. */
interface Proposal {
  /** The instructions it was worked out for; it holds all of them, so it would undo what changed since. */
  from: string;
  persona: string;
  changed: Array<{ title: string; gone: string[]; added: string[] }>;
  taken?: boolean;
}
type Line = { by: "owner"; text: string } | { by: "bot"; text: string } | { by: "change"; proposal: Proposal };
type Mode = "try" | "change";

const HINTS: Record<Mode, string[]> = {
  try: ["给我看看你会怎么介绍自己", "有人问你一个你不知道的事，你怎么答？"],
  change: ["以后回复短一点", "拿不准的都先问我"],
};

const linesOf = (sections: SoulSection[], title: string) =>
  (sections.find((s) => s.title === title)?.text ?? "").split("\n").filter((l) => l.trim());

/** The lines each section would gain and lose. */
export function sectionChanges(before: string, after: string): Proposal["changed"] {
  const [old, next] = [readSections(before), readSections(after)];
  const titles = [...new Set([...next, ...old].map((s) => s.title))];
  return titles
    .map((title) => {
      const [was, is] = [linesOf(old, title), linesOf(next, title)];
      return { title, gone: was.filter((l) => !is.includes(l)), added: is.filter((l) => !was.includes(l)) };
    })
    .filter((c) => c.gone.length || c.added.length);
}

/** Try a sentence on the Bot, or say what should change; neither opens a task. */
export function TrialPane({ bot, persona, onChanged }: { bot: Agent; persona: string; onChanged: () => void }) {
  const shell = useShell();
  const [mode, setMode] = useState<Mode>("try");
  const [log, setLog] = useState<Line[]>([]);
  const [taking, setTaking] = useState(false);
  const attempt = useTryBot();
  const reword = useRewordBot();
  const update = useUpdateAgent().mutateAsync;
  const busy = attempt.isPending || reword.isPending;

  const add = (line: Line) => setLog((l) => [...l, line]);
  const send = async (text: string) => {
    const said: Said[] = [...log.flatMap((l) => (l.by === "change" ? [] : [l])), { by: "owner", text }];
    add({ by: "owner", text });
    try {
      if (mode === "try") {
        add({ by: "bot", text: await attempt.mutateAsync({ id: bot.id, persona, said: said.slice(-20) }) });
        return;
      }
      const next = await reword.mutateAsync({ id: bot.id, wish: text, persona });
      const changed = sectionChanges(persona, next);
      if (changed.length) add({ by: "change", proposal: { from: persona, persona: next, changed } });
      else add({ by: "bot", text: "说明里已经是这样了，不用改。" });
    } catch (error) {
      setLog((l) => l.slice(0, -1));
      throw error;
    }
  };
  const take = async (proposal: Proposal) => {
    if (taking) return;
    setTaking(true);
    try {
      await update({ agentId: bot.id, body: { persona: proposal.persona } });
      setLog((l) => l.map((x) => (x.by === "change" && x.proposal === proposal ? { by: "change", proposal: { ...proposal, taken: true } } : x)));
      onChanged();
    } catch (error) {
      shell.failed(error, "没改成，请重试");
    } finally {
      setTaking(false);
    }
  };
  const leave = (proposal: Proposal) => setLog((l) => l.filter((x) => x.by !== "change" || x.proposal !== proposal));

  return (
    <>
      <PaneHead title="试一试" />
      <div className="pb chat">
        <div className="col">
          {log.length ? (
            log.map((l, i) =>
              l.by === "owner" ? (
                <div key={i} className="me">
                  {l.text}
                </div>
              ) : l.by === "bot" ? (
                <div key={i} className="say">
                  <Markdown text={l.text} />
                </div>
              ) : (
                <div key={i} className="chg1">
                  {l.proposal.changed.map((c) => (
                    <div key={c.title}>
                      <small>{c.title ? `「${c.title}」里` : "开头"}</small>
                      {c.gone.map((t) => (
                        <p key={t} className="cut">
                          {t}
                        </p>
                      ))}
                      {c.added.map((t) => (
                        <p key={t} className="ins">
                          {t}
                        </p>
                      ))}
                    </div>
                  ))}
                  <div className="acts">
                    {l.proposal.taken ? (
                      <span className="hint">改好了，下一句就按新的来</span>
                    ) : l.proposal.from !== persona ? (
                      <span className="hint">说明后来又改过，这条不能直接用了。还要的话，再说一遍</span>
                    ) : (
                      <>
                        <Button kind="pri" busy={taking} onClick={() => void take(l.proposal)}>
                          就这样改
                        </Button>
                        <Button onClick={() => leave(l.proposal)}>不改</Button>
                      </>
                    )}
                  </div>
                </div>
              ),
            )
          ) : (
            <>
              <p className="none">问它一句看看效果，或者说哪里要改。这里说的不会开任务，也不会被记住。</p>
              <div className="tries v">
                {HINTS[mode].map((text) => (
                  <button key={text} type="button" onClick={() => void send(text).catch((e: unknown) => shell.failed(e))}>
                    {text}
                  </button>
                ))}
              </div>
            </>
          )}
          {busy ? (
            <div className="work live" role="status">
              <span className="spin" />
              <span className="shim">{mode === "try" ? "在想" : "在改说明"}</span>
            </div>
          ) : null}
        </div>
      </div>
      <div className="pdock">
        <div className="as">
          <Segmented<Mode>
            label="这句话是"
            options={[
              ["try", "试着跟它说"],
              ["change", "说哪里要改"],
            ]}
            value={mode}
            onChange={setMode}
          />
        </div>
        <Composer draft={`try:${bot.id}`} label={mode === "try" ? "试一句" : "比如：退款都先问我"} onSend={send} />
      </div>
    </>
  );
}
