import { useOwnerProfile, useSaveOwnerProfile } from "../api/memories";
import { useAgentDetail, useAgents, useUpdateAgent } from "../api/queries";
import type { Agent } from "../api/types";
import { OWNER_SECTION, readSections, withSection } from "../bots/soulSections";
import { TextByHeading } from "../bots/TextByHeading";
import { useShell } from "../frame/shell";
import { Pick } from "../ui/controls";
import { BotMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import { SavedInput } from "../ui/SavedText";
import { useGeneral } from "./useGeneral";
import { hereZone, zoneName, zones } from "./zones";

/** Who the owner is: once for every Bot, and differently for one of them. */
export function OwnerPart() {
  const shell = useShell();
  const profile = useOwnerProfile().data;
  const save = useSaveOwnerProfile().mutateAsync;
  const bots = useAgents().data?.items ?? [];
  const { general, change } = useGeneral();
  const zone = general?.timezone;
  const here = hereZone();
  return (
    <>
      <p className="lead">都可以空着。聊着聊着 Bot 会问你要不要记下来，你也可以在这里直接改。</p>
      <Section title="所有 Bot 都知道的事" about="每次开口前都会读" />
      <div className="paper">
        {profile ? (
          <TextByHeading
            label="所有 Bot 都知道的事"
            placeholder={"比如：\n叫我小林\n做两个产品，一个人\n先说结论，回复短一点"}
            text={profile.body_md}
            onSave={(text) => void save(text).catch((error: unknown) => shell.failed(error, "没存上，请重试"))}
          />
        ) : null}
        <footer>
          <span className="mono">{profile?.path}</span>
        </footer>
      </div>
      <Section title="时间" />
      <Card>
        <Row title="时区" about="定时的事、「今天」和夜里不打扰都按它算">
          <Pick
            label={`时区：${zoneName(zone)}`}
            disabled={!zone}
            onOpen={(at) =>
              shell.menu(
                at,
                zones(zone).map(({ id, often }) => ({
                  label: zoneName(id),
                  detail: id === here ? `${id}，这台电脑` : id,
                  on: id === zone,
                  hidden: !often,
                  run: () => void change({ timezone: id }),
                })),
                { find: "搜时区" },
              )
            }
          >
            <span className="el">{zoneName(zone)}</span>
          </Pick>
        </Row>
      </Card>
      <Section title="在某个 Bot 那里换个身份" about="不填就用上面这份" />
      <Card>
        {bots.map((bot) => (
          <OwnerFor key={bot.id} bot={bot} />
        ))}
      </Card>
    </>
  );
}

function OwnerFor({ bot }: { bot: Agent }) {
  const shell = useShell();
  const body = useAgentDetail(bot.id).data?.soul?.body_md;
  const update = useUpdateAgent().mutateAsync;
  const own = readSections(body ?? "").find((s) => s.title === OWNER_SECTION)?.text ?? "";
  return (
    <Row icon={<BotMark bot={bot} size="l" />} title={bot.name}>
      <SavedInput
        className="in wide"
        label={`在「${bot.name}」那里你是谁`}
        placeholder="和上面一样"
        disabled={body === undefined}
        value={own}
        onSave={(text) =>
          void update({ agentId: bot.id, body: { persona: withSection(body ?? "", OWNER_SECTION, text.trim(), { drop: true }) } }).catch(
            (error: unknown) => shell.failed(error, "没存上，请重试"),
          )
        }
      />
    </Row>
  );
}
