import { useOwnerProfile, useSaveOwnerProfile } from "../api/memories";
import { useAgentDetail, useAgents, useUpdateAgent } from "../api/queries";
import type { Agent } from "../api/types";
import { OWNER_SECTION, readSections, withSection } from "../bots/soulSections";
import { TextByHeading } from "../bots/TextByHeading";
import { useSaving, useShell } from "../frame/shell";
import { Pick } from "../ui/controls";
import { BotMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import { SavedInput } from "../ui/SavedText";
import { useGeneral } from "./useGeneral";
import { hereZone, zoneName, zones } from "./zones";

/** Who the owner is: once for every Bot, and differently for one of them. */
export function OwnerPart() {
  const shell = useShell();
  const saving = useSaving();
  const profile = useOwnerProfile().data;
  const save = useSaveOwnerProfile().mutateAsync;
  const bots = useAgents().data?.items ?? [];
  const { general, change } = useGeneral();
  const zone = general?.timezone;
  const here = hereZone();
  return (
    <>
      <Section title="所有 Bot 共用" />
      <div className="paper">
        {profile ? (
          <TextByHeading
            label="个人资料"
            placeholder={"例如：\n称呼：小林\n工作：独立开发两个产品\n偏好：先说结论，回复简短"}
            text={profile.body_md}
            onSave={(text) => saving(save(text))}
          />
        ) : null}
        <footer>
          <span className="mono">{profile?.path}</span>
        </footer>
      </div>
      <Card className="mt">
        <Row title="时区">
          <Pick
            label={`时区：${zoneName(zone)}`}
            disabled={!zone}
            onOpen={(at) =>
              shell.menu(
                at,
                zones(zone).map(({ id, often }) => ({
                  label: zoneName(id),
                  detail: id === here ? `${id}，本机` : id,
                  on: id === zone,
                  hidden: !often,
                  run: () => void change({ timezone: id }),
                })),
                { find: "搜索时区" },
              )
            }
          >
            <span className="el">{zoneName(zone)}</span>
          </Pick>
        </Row>
      </Card>
      <Section title="在各 Bot 中的身份" />
      <Card>
        {bots.map((bot) => (
          <OwnerFor key={bot.id} bot={bot} />
        ))}
      </Card>
    </>
  );
}

function OwnerFor({ bot }: { bot: Agent }) {
  const saving = useSaving();
  const body = useAgentDetail(bot.id).data?.soul?.body_md;
  const update = useUpdateAgent().mutateAsync;
  const own = readSections(body ?? "").find((s) => s.title === OWNER_SECTION)?.text ?? "";
  return (
    <Row icon={<BotMark bot={bot} size="l" />} title={bot.name}>
      <SavedInput
        className="in wide"
        label={`在「${bot.name}」中的身份`}
        placeholder="同个人资料"
        disabled={body === undefined}
        value={own}
        onSave={(text) =>
          saving(update({ agentId: bot.id, body: { persona: withSection(body ?? "", OWNER_SECTION, text.trim(), { drop: true }) } }))
        }
      />
    </Row>
  );
}
