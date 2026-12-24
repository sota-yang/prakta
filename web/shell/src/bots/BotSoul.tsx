import { useMemories } from "../api/memories";
import { useAgentDetail, useSkills, useUpdateAgent } from "../api/queries";
import { AGENT_COLORS, type Agent } from "../api/types";
import { go } from "../frame/route";
import { useSaving, useShell } from "../frame/shell";
import { Icon, type IconName } from "../icons";
import { BotModel } from "../models/SessionModel";
import { Button } from "../ui/controls";
import { BotMark } from "../ui/marks";
import { Card, Section } from "../ui/rows";
import { SavedInput } from "../ui/SavedText";
import { BotFrame, botPath } from "./BotFrame";
import { ProfilePane } from "./ProfilePane";
import { OWNER_SECTION, ownWords, readSections, withSection } from "./soulSections";
import { TextByHeading } from "./TextByHeading";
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
  const saving = useSaving();
  const detail = useAgentDetail(bot.id).data;
  const update = useUpdateAgent().mutateAsync;
  const memories = useMemories(bot.id).data?.total;
  const skills = useSkills().data?.items.filter((s) => s.used_by.includes(bot.id)).length;
  const body = detail?.soul?.body_md ?? "";
  const own = readSections(body).find((s) => s.title === OWNER_SECTION)?.text ?? "";

  const change = (next: Record<string, unknown>) => saving(update({ agentId: bot.id, body: next }));
  const face = (at: HTMLElement) =>
    shell.menu(at, [
      { heading: "颜色" },
      ...AGENT_COLORS.map(([id, label]) => ({
        label,
        icon: <BotMark bot={{ icon: bot.icon, color: id }} />,
        on: bot.color === id,
        run: () => void change({ color: id }),
      })),
      { heading: "图标" },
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
    return null;
  };
  const open = (what: string) => {
    go(botPath(bot.id, "soul", what));
    shell.pane.set(true);
  };

  return (
    <BotFrame bot={bot} tab="soul" pane={beside ? { id: beside, body: pane() } : null}>
      <div className="bothead">
        <button type="button" className="avbtn" aria-label="更换头像" title="更换头像" aria-haspopup="menu" onClick={(e) => face(e.currentTarget)}>
          <BotMark bot={bot} size="xxl" />
        </button>
        <div className="x">
          <SavedInput className="ttl" label="名称" value={bot.name} required onSave={(name) => change({ name: name.trim() })} />
          <SavedInput
            className="sub"
            label="简介"
            placeholder="简介"
            value={bot.description ?? ""}
            onSave={(text) => change({ description: text.trim() })}
          />
          <div className="mdls">
            <BotModel bot={bot} />
          </div>
        </div>
      </div>

      <Section title="指令" />
      <div className="paper">
        {detail ? (
          <TextByHeading
            text={body}
            except={OWNER_SECTION}
            label="指令"
            placeholder="角色、职责、工作方式和限制"
            onSave={(persona) => change({ persona })}
          />
        ) : null}
        <footer>
          <span className="mono">{detail?.soul?.path}</span>
          <button type="button" className="tx" onClick={() => open("whole")}>
            编辑全文
          </button>
        </footer>
      </div>

      <Section title="其他上下文" />
      <Card>
        <button type="button" className="line tr" aria-current={beside === "user" || undefined} onClick={() => open("user")}>
          <Icon name="person" />
          <span className="x">
            <span>个人资料</span>
          </span>
          <span className="mut mono">USER.md</span>
        </button>
        <div className="row">
          <span className="ic">
            <Icon name="identity" />
          </span>
          <span className="x">
            在此 Bot 中的身份<small>留空则使用个人资料</small>
          </span>
          <SavedInput
            className="in wide"
            label="在此 Bot 中的身份"
            placeholder="例如：对外只用真名"
            value={own}
            onSave={async (text) => (await change({ persona: withSection(body, OWNER_SECTION, text.trim(), { drop: true }) })) && ownWords(text)}
          />
        </div>
        <button type="button" className="line tr" onClick={() => go(botPath(bot.id, "memory"))}>
          <Icon name="mem" />
          <span className="x">
            <span>记忆</span>
          </span>
          {memories === undefined ? null : <span className="mut">{memories} 条</span>}
        </button>
        <button type="button" className="line tr" onClick={() => go(botPath(bot.id, "tools"))}>
          <Icon name="skill" />
          <span className="x">
            <span>技能</span>
          </span>
          {skills === undefined ? null : <span className="mut">{skills} 个</span>}
        </button>
      </Card>
      <Button kind="quiet" className="mt" onClick={() => go(botPath(bot.id, "history"))}>
        变更记录
      </Button>
    </BotFrame>
  );
}
