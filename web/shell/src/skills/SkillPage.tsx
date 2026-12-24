import { useAgents, usePlugins, useSkillFile, useSkills } from "../api/queries";
import { useDeleteSkill, useSaveSkill, useSetBotSkill } from "../api/skills";
import type { Skill } from "../api/types";
import { TextByHeading } from "../bots/TextByHeading";
import { Page } from "../frame/Page";
import { go } from "../frame/route";
import { useSaving, useShell } from "../frame/shell";
import { setupPane } from "../setup/SetupPane";
import { useStartSetup } from "../setup/useStartSetup";
import { Button, Switch } from "../ui/controls";
import { Markdown } from "../ui/Markdown";
import { BotMark } from "../ui/marks";
import { Card, Hero, Row, Section } from "../ui/rows";
import { authorOf, SkillMark } from "./marks";

const MAIN = "SKILL.md";

/** What stands before the steps, the `---` lines and the title, and the steps. */
function splitSteps(content: string): [string, string] {
  const head = /^(---\r?\n[\s\S]*?\r?\n---\r?\n?)?(\s*# .*\n+)?/.exec(content)![0];
  return [head, content.slice(head.length)];
}

/** One skill: its steps, and the Bots that use it. */
export function SkillPage({ skillId }: { skillId: string }) {
  const { data, isError } = useSkills();
  const skill = data?.items.find((s) => s.id === skillId);
  return (
    <Page pane={skill && !skill.read_only ? setupPane("skill", skillId) : null}>
      <div className="page mid" key={skillId}>
        {skill ? <OneSkill skill={skill} /> : data || isError ? <p className="none pad">技能不存在</p> : null}
      </div>
    </Page>
  );
}

function OneSkill({ skill }: { skill: Skill }) {
  const shell = useShell();
  const saving = useSaving();
  const setUp = useStartSetup();
  const bots = useAgents().data?.items;
  const plugins = usePlugins().data?.items;
  const { data: file, isError } = useSkillFile(skill.id, MAIN);
  const save = useSaveSkill().mutateAsync;
  const remove = useDeleteSkill().mutateAsync;
  const give = useSetBotSkill().mutateAsync;
  const [head, steps] = splitSteps(file?.content ?? "");
  const erase = async () => {
    if (!(await shell.ask({ title: `删除「${skill.title}」？`, confirm: "删除", danger: true }))) return;
    try {
      await remove(skill.id);
      go("skills", { replace: true });
    } catch (error) {
      shell.failed(error, "删除失败，请重试");
    }
  };
  return (
    <>
      <Hero icon={<SkillMark skill={skill} bots={bots} plugins={plugins} />} title={skill.title} about={skill.description}>
        {skill.read_only ? null : (
          <Button size="md" onClick={() => void setUp({ kind: "skill", id: skill.id })}>
            让主 Bot 配置
          </Button>
        )}
      </Hero>
      <Section title="步骤" />
      <div className="paper">
        {!file ? (
          isError ? <p className="none">加载失败</p> : null
        ) : skill.read_only ? (
          <Markdown text={steps} />
        ) : (
          <TextByHeading
            text={steps}
            label="步骤"
            placeholder="1. 先……"
            onSave={(text) => saving(save({ skillId: skill.id, path: MAIN, content: `${head}${text}` }))}
          />
        )}
        <footer>
          <span>{authorOf(skill, bots, plugins)}</span>
          <span className="mono">{skill.path}</span>
        </footer>
      </div>
      {skill.author === "bot" ? null : (
        <Section title="使用范围">
          <Card>
            {bots
              ?.filter((b) => skill.available_to.includes(b.id))
              .map((b) => (
                <Row key={b.id} icon={<BotMark bot={b} size="l" />} title={b.name}>
                  <Switch
                    on={skill.used_by.includes(b.id)}
                    label={`${b.name}使用「${skill.title}」`}
                    onChange={(on) => void give({ agentId: b.id, skillId: skill.id, on }).catch((e: unknown) => shell.failed(e))}
                  />
                </Row>
              ))}
          </Card>
        </Section>
      )}
      {skill.read_only ? null : (
        <Button kind="danger" className="mt" onClick={() => void erase()}>
          删除
        </Button>
      )}
    </>
  );
}
