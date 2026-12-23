import { useState } from "react";
import { useMemories } from "../api/memories";
import { useAgentDetail, useSkills, useUpdateAgent } from "../api/queries";
import { AGENT_COLORS, type Agent } from "../api/types";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon, type IconName } from "../icons";
import { BotModel } from "../models/SessionModel";
import { Button, cx } from "../ui/controls";
import { BotMark } from "../ui/marks";
import { Card, Section } from "../ui/rows";
import { SavedInput, SavedTextArea } from "../ui/SavedText";
import { BotFrame, botPath } from "./BotFrame";
import { ProfilePane } from "./ProfilePane";
import { OWNER_SECTION, readSections, withSection, writeSections, type SoulSection } from "./soulSections";
import { TrialPane } from "./TrialPane";
import { WholeSoulPane } from "./WholeSoulPane";

const FACES: ReadonlyArray<readonly [IconName, string]> = [
  ["auto", "星星"],
  ["headset", "耳机"],
  ["code", "代码"],
  ["brief", "公文包"],
  ["search", "放大镜"],
  ["edit", "笔"],
  ["bars", "图表"],
  ["web", "地球"],
];

/** What a Bot is told, by its sections; every text here is in its files. */
export function BotSoul({ bot, beside }: { bot: Agent; beside?: string }) {
  const shell = useShell();
  const detail = useAgentDetail(bot.id).data;
  const update = useUpdateAgent().mutateAsync;
  const memories = useMemories(bot.id).data?.total;
  const skills = useSkills().data?.items.filter((s) => s.used_by.includes(bot.id)).length;
  // Counts the changes made for the owner, so that the text shows it.
  const [changed, setChanged] = useState(0);
  const body = detail?.soul?.body_md ?? "";
  const sections = readSections(body);
  const own = sections.find((s) => s.title === OWNER_SECTION)?.text ?? "";

  const change = async (next: Record<string, unknown>) => {
    try {
      await update({ agentId: bot.id, body: next });
    } catch (error) {
      shell.failed(error, "没存上，请重试");
    }
  };
  const write = (index: number, part: Partial<SoulSection>) =>
    void change({ persona: writeSections(sections.map((s, i) => (i === index ? { ...s, ...part } : s))) });
  const face = (at: HTMLElement) =>
    shell.menu(at, [
      { heading: "颜色" },
      ...AGENT_COLORS.map(([id, label]) => ({
        label,
        icon: <BotMark bot={{ icon: bot.icon, color: id }} />,
        on: bot.color === id,
        run: () => void change({ color: id }),
      })),
      { heading: "图案" },
      ...FACES.map(([id, label]) => ({
        label,
        icon: <Icon name={id} />,
        on: (bot.icon || "auto") === id,
        run: () => void change({ icon: id }),
      })),
    ]);
  const pane = () => {
    if (beside === "user") return <ProfilePane back={() => go(botPath(bot.id, "soul"))} />;
    if (beside === "whole") return <WholeSoulPane bot={bot} body={body} back={() => go(botPath(bot.id, "soul"))} />;
    return <TrialPane bot={bot} persona={body} onChanged={() => setChanged((n) => n + 1)} />;
  };
  const open = (what: string) => {
    go(botPath(bot.id, "soul", what));
    shell.pane.set(true);
  };

  return (
    <BotFrame bot={bot} tab="soul" pane={{ id: beside ?? "trial", body: pane() }}>
      <div className="bothead">
        <button type="button" className="avbtn" aria-label="换头像和颜色" title="换头像和颜色" aria-haspopup="menu" onClick={(e) => face(e.currentTarget)}>
          <BotMark bot={bot} size="xxl" />
        </button>
        <div className="x">
          <SavedInput className="ttl" label="名字" value={bot.name} onSave={(name) => void (name.trim() && change({ name: name.trim() }))} />
          <SavedInput
            className="sub"
            label="一句话介绍"
            placeholder="一句话说说它负责什么"
            value={bot.description ?? ""}
            onSave={(text) => void change({ description: text.trim() })}
          />
          <div className="mdls">
            <BotModel bot={bot} />
          </div>
        </div>
      </div>

      <Section title="它照着做的说明" about="你来写，每次开口前都会读" />
      <div className={cx("paper", changed > 0 && "flash")} key={changed}>
        {sections.map((s, i) =>
          s.title === OWNER_SECTION ? null : (
            <section key={`${i}-${s.title}`}>
              {s.title ? <h3>{s.title}</h3> : null}
              <SavedTextArea className="pt" label={s.title || "开头"} rows={2} value={s.text} onSave={(text) => write(i, { text })} />
            </section>
          ),
        )}
        {detail && !sections.length ? (
          <SavedTextArea
            className="pt"
            label="说明"
            rows={4}
            placeholder="它是谁、怎么做事、什么不做"
            value=""
            onSave={(text) => void change({ persona: `${text.trim()}\n` })}
          />
        ) : null}
        <footer>
          <span className="mono">{detail?.soul?.path}</span>
          <button type="button" className="tx" onClick={() => open("whole")}>
            整份一起改
          </button>
        </footer>
      </div>

      <Section title="它还会读" />
      <Card>
        <button type="button" className="line tr" aria-current={beside === "user" || undefined} onClick={() => open("user")}>
          <Icon name="person" />
          <span className="x">
            <span>关于你</span>
            <small>所有 Bot 共用一份，每次都读</small>
          </span>
          <span className="mut mono">USER.md</span>
        </button>
        <div className="row">
          <span className="ic">
            <Icon name="identity" />
          </span>
          <span className="x">
            在它这里，你是<small>不填就用「关于你」</small>
          </span>
          <SavedInput
            className="in wide"
            label="在它这里，你是谁"
            placeholder="比如：对外只用真名"
            value={own}
            onSave={(text) => void change({ persona: withSection(body, OWNER_SECTION, text.trim(), { drop: true }) })}
          />
        </div>
        <button type="button" className="line tr" onClick={() => go(botPath(bot.id, "memory"))}>
          <Icon name="mem" />
          <span className="x">
            <span>它的记忆</span>
            <small>它自己记的。标题每次都读，正文用到才打开</small>
          </span>
          {memories === undefined ? null : <span className="mut">{memories} 条</span>}
        </button>
        <button type="button" className="line tr" onClick={() => go(botPath(bot.id, "tools"))}>
          <Icon name="skill" />
          <span className="x">
            <span>技能</span>
            <small>做某类事的步骤，用到才打开</small>
          </span>
          {skills === undefined ? null : <span className="mut">{skills} 个</span>}
        </button>
      </Card>
      <Button kind="quiet" className="mt" onClick={() => go(botPath(bot.id, "history"))}>
        看它改过什么
      </Button>
    </BotFrame>
  );
}
