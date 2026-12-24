import { useEffect, useRef, useState, type ReactNode } from "react";
import { useOwnerProfile, useSaveOwnerProfile } from "../api/memories";
import { useAgents, useModels, usePlugins } from "../api/queries";
import { useOpenTask } from "../api/tasks";
import type { Plugin } from "../api/types";
import { botPath } from "../bots/BotFrame";
import { Composer } from "../conversation/Composer";
import { Page, PageWho, PaneHead } from "../frame/Page";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { stateOf } from "../plugins/state";
import { useConnect } from "../plugins/useConnect";
import { Button, cx } from "../ui/controls";
import { Markdown } from "../ui/Markdown";
import { BotMark, PluginMark } from "../ui/marks";
import { Card, Row } from "../ui/rows";
import { factOf, nameIn, withFact } from "./facts";

type Step = "call" | "work" | "services" | "habits" | "first";
const STEPS: Step[] = ["call", "work", "services", "habits", "first"];

const ASKS: Record<Step, string> = {
  call: "接好了，我能说话了。以后什么事都可以交给我。\n\n先问你几句，不想答就跳过，以后随时能改。怎么称呼你？",
  work: "你平时主要忙什么？说一两句就行。",
  services: "这些你在用吗？接上我就能帮你看着。",
  habits: "有没有什么习惯要我记住？",
  first: "记好了。现在就交给我一件事试试？",
};
const HABITS = ["先说结论", "回复短一点", "花钱的事先问我", "对外发消息前先给我看"];
const TRIES = ["帮我把今天要做的事理一理", "每天早上 8 点半给我一段汇总", "把这周的进展写成周报"];
const CALL = "怎么称呼";
const WORK = "在忙什么";
const HABIT = "习惯";

interface Line {
  by: "bot" | "owner";
  text: string;
}

/**
 * The main Bot's first questions. Their words are fixed: nothing here waits
 * for a model, and each answer is in `USER.md` as soon as it is given.
 */
export function FirstQuestions() {
  const shell = useShell();
  const bot = useAgents().data?.items.find((b) => b.is_owner_assistant);
  const { data: profile, refetch } = useOwnerProfile();
  const save = useSaveOwnerProfile().mutateAsync;
  const openTask = useOpenTask().mutateAsync;
  const [step, setStep] = useState<Step>("call");
  const [log, setLog] = useState<Line[]>([{ by: "bot", text: ASKS.call }]);
  const [habits, setHabits] = useState<string[]>([]);
  const plugins = usePlugins().data?.items;
  const [onBefore, setOnBefore] = useState<string[]>();
  if (plugins && !onBefore) setOnBefore(plugins.filter((p) => stateOf(p) === "on").map((p) => p.id));
  const added = plugins?.filter((p) => stateOf(p) === "on" && onBefore && !onBefore.includes(p.id)) ?? [];
  const end = useRef<HTMLDivElement>(null);
  const doc = profile?.body_md ?? "";
  const known = { call: factOf(doc, CALL), work: factOf(doc, WORK), habits: factOf(doc, HABIT) };

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [step]);

  const next = (said?: string) => {
    const to = STEPS[STEPS.indexOf(step) + 1]!;
    setLog((now) => [...now, ...(said ? [{ by: "owner" as const, text: said }] : []), { by: "bot", text: ASKS[to] }]);
    setStep(to);
  };
  const note = async (label: string, answer: string, said: string) => {
    // The whole file is written: without what is in it, that would be lost.
    const now = profile ?? (await refetch()).data;
    if (!now) throw new Error("没读到已经记下的，请重试");
    await save(withFact(now.body_md, label, answer));
    next(said);
  };
  const chat = () => bot && go(botPath(bot.id));
  const begun = useRef(false);
  const begin = async (prompt: string) => {
    if (begun.current) return;
    begun.current = true;
    try {
      const task = await openTask({ prompt, bot_id: bot?.id });
      go(path("t", task.id));
    } catch (error) {
      begun.current = false;
      throw error;
    }
  };
  const say = (text: string): Promise<unknown> => {
    if (step === "call") return note(CALL, nameIn(text) || text, text);
    if (step === "work") return note(WORK, text, text);
    if (step === "habits") return note(HABIT, [...habits, text].join("；"), [...habits, text].join("\n"));
    return begin(text);
  };

  const box = (label: string) => <Composer key={step} draft={`start:${step}`} label={label} onSend={say} autoFocus />;
  const old = (value: string, example: string) => (value ? `现在记着：${value}` : example);

  return (
    <Page
      head={bot ? <PageWho mark={<BotMark bot={bot} size="l" />} name={bot.name} about="先认识一下" /> : null}
      pane={{ id: "written", body: <Written doc={doc} path={profile?.path} added={added} /> }}
      scroll={false}
    >
      <div className="thread" aria-live="polite">
        <div className="col">
          {log.map((l, i) =>
            l.by === "owner" ? (
              <div key={i} className="me">
                {l.text}
              </div>
            ) : (
              <div key={i} className="say">
                <Markdown text={l.text} />
              </div>
            ),
          )}
          {step === "services" ? <Services onDone={next} /> : null}
          {step === "habits" ? (
            <Choices
              all={HABITS}
              chosen={habits}
              onToggle={(h) => setHabits((now) => (now.includes(h) ? now.filter((x) => x !== h) : [...now, h]))}
              act={
                habits.length ? (
                  <Button
                    kind="pri"
                    onClick={() =>
                      void note(HABIT, habits.join("；"), habits.join("\n")).catch((error: unknown) => shell.failed(error, "没记上，请重试"))
                    }
                  >
                    记住这些
                  </Button>
                ) : null
              }
            />
          ) : null}
          {step === "first" ? (
            <Choices
              all={TRIES}
              onToggle={(t) => void begin(t).catch((error: unknown) => shell.failed(error, "没开成，请重试"))}
              act={<Button onClick={chat}>先随便聊聊</Button>}
            />
          ) : null}
          <div ref={end} />
        </div>
      </div>
      {step === "services" ? null : (
        <div className="dock">
          <div className="col">
            {step === "call"
              ? box(old(known.call, "比如：小林"))
              : step === "work"
                ? box(old(known.work, "比如：做两个产品，一个人"))
                : step === "habits"
                  ? box(old(known.habits, "或者自己写一条"))
                  : box("说说要做什么")}
            {step === "first" ? null : <Skips onOne={() => next()} onAll={chat} />}
          </div>
        </div>
      )}
    </Page>
  );
}

function Skips({ onOne, onAll }: { onOne: () => void; onAll: () => void }) {
  return (
    <div className="acts c">
      <Button kind="quiet" onClick={onOne}>
        跳过
      </Button>
      <Button kind="quiet" onClick={onAll}>
        后面都跳过
      </Button>
    </div>
  );
}

function Choices({ all, chosen, onToggle, act }: { all: string[]; chosen?: string[]; onToggle: (choice: string) => void; act?: ReactNode }) {
  return (
    <div className="stx">
      <div className="tries v">
        {all.map((c) => (
          <button key={c} type="button" className={cx(chosen?.includes(c) && "on")} aria-pressed={chosen?.includes(c)} onClick={() => onToggle(c)}>
            {c}
          </button>
        ))}
      </div>
      {act ? <div className="acts">{act}</div> : null}
    </div>
  );
}

/** Sources of models are connected already, and what is on needs no asking. */
const worthAsking = (p: Plugin) => !p.builtin && !p.brings?.includes("models") && p.has_settings !== false;

function Services({ onDone }: { onDone: (said?: string) => void }) {
  const plugins = usePlugins().data?.items ?? [];
  // What there was when the question came up: a service that is connected stays in its place.
  const [ids] = useState(() => plugins.filter((p) => worthAsking(p) && stateOf(p) !== "on").map((p) => p.id));
  const { connect, busy } = useConnect();
  const shown = ids.flatMap((id) => plugins.find((p) => p.id === id) ?? []);
  const connected = shown.filter((p) => stateOf(p) === "on").map((p) => p.name);
  return (
    <div className="stx">
      <Card empty="能接的都接上了">
        {shown.map((p) => {
          const on = stateOf(p) === "on";
          return (
            <Row key={p.id} icon={<PluginMark icon={p.icon} id={p.id} size="l" />} title={p.name} about={p.desc}>
              {on ? (
                <span className="v ok">接上了</span>
              ) : (
                <Button disabled={busy} onClick={() => void connect(p)}>
                  连接
                </Button>
              )}
            </Row>
          );
        })}
      </Card>
      <div className="acts">
        <Button kind={connected.length ? "pri" : "plain"} onClick={() => onDone(connected.length ? `接上了${connected.join("、")}` : undefined)}>
          {connected.length ? "就这些" : "先不接"}
        </Button>
      </div>
    </div>
  );
}

/** What is known by now, beside the questions it came from. */
function Written({ doc, path: file, added }: { doc: string; path?: string; added: Plugin[] }) {
  const config = useModels().data;
  const lines = doc.split("\n").flatMap((l) => (/^- /.test(l) ? [l.slice(2)] : []));
  const model = config?.models.find((m) => m.id === config.default_model);
  return (
    <>
      <PaneHead title="它记下的" />
      <div className="pb">
        <h3>关于你</h3>
        {lines.length ? (
          <ul className="wrote">
            {lines.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        ) : (
          <p className="none">你说一句，这里就多一行。全空着也能用。</p>
        )}
        <h3>接上的</h3>
        <Card>
          {config?.sources.filter((s) => s.model_count).map((s) => (
            <Row key={s.id} icon={<PluginMark icon={s.icon} id={s.plugin_id ?? s.id} size="l" />} title={s.title} about={`${s.model_count} 个模型${model?.source === s.id ? `，先用 ${model.title}` : ""}`} />
          ))}
          {added.map((p) => (
            <Row key={p.id} icon={<PluginMark icon={p.icon} id={p.id} size="l" />} title={p.name} />
          ))}
        </Card>
        <p className="path">
          <span className="mono">{file}</span>
        </p>
      </div>
    </>
  );
}

