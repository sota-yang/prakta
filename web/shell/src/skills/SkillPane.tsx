import { useAgents, usePlugins, useSkillFile, useSkills } from "../api/queries";
import { useDeleteSkill, useSaveSkill, useSetBotSkill } from "../api/skills";
import type { Skill } from "../api/types";
import { PaneHead } from "../frame/Page";
import { useShell } from "../frame/shell";
import { Button, Switch } from "../ui/controls";
import { EditableDoc } from "../ui/EditableDoc";
import { BotMark } from "../ui/marks";
import { authorOf } from "./marks";

const MAIN = "SKILL.md";

/** `---` lines, and the text after them. */
function splitHeader(content: string): [string, string] {
  const m = /^---\r?\n[\s\S]*?\r?\n---\r?\n?/.exec(content);
  return m ? [m[0], content.slice(m[0].length)] : ["", content];
}

/** One skill: its steps, and the Bots that use it. */
export function SkillPane({ skillId, back }: { skillId: string; back?: () => void }) {
  const { data, isError } = useSkills();
  const skill = data?.items.find((s) => s.id === skillId);
  if (!skill) {
    return (
      <>
        <PaneHead title={data || isError ? "找不到了" : ""} back={back} />
        <div className="pb">{data || isError ? <p className="none">这个技能已经不在了</p> : <span className="spin" />}</div>
      </>
    );
  }
  return <OneSkill skill={skill} back={back} />;
}

function OneSkill({ skill, back }: { skill: Skill; back?: () => void }) {
  const shell = useShell();
  const bots = useAgents().data?.items;
  const plugins = usePlugins().data?.items;
  const { data: file, isError } = useSkillFile(skill.id, MAIN);
  const save = useSaveSkill().mutateAsync;
  const remove = useDeleteSkill().mutateAsync;
  const give = useSetBotSkill().mutateAsync;
  const [header, steps] = splitHeader(file?.content ?? "");
  const erase = async () => {
    const sure = await shell.ask({ title: `删掉「${skill.title}」？`, note: "用它的 Bot 从下一句话起就没有这个技能了。", confirm: "删掉", danger: true });
    if (!sure) return;
    try {
      await remove(skill.id);
      back?.();
    } catch (error) {
      shell.failed(error);
    }
  };
  return (
    <>
      <PaneHead title={skill.title} back={back} />
      {file ? (
        <EditableDoc
          text={steps.replace(/^\s*# .*\n+/, "")}
          name={MAIN}
          onSave={
            skill.read_only
              ? undefined
              : (text) => save({ skillId: skill.id, path: MAIN, content: `${header}${/^\s*# .*\n+/.exec(steps)?.[0] ?? ""}${text}` })
          }
          acts={
            skill.read_only ? undefined : (
              <Button kind="quiet" className="danger" onClick={() => void erase()}>
                删掉
              </Button>
            )
          }
        >
          {skill.description ? (
            <dl className="goal small">
              <dt>什么时候用</dt>
              <dd>{skill.description}</dd>
            </dl>
          ) : null}
          {skill.author !== "bot" ? (
            <>
              <h3>谁会用</h3>
              <div className="card">
                {(bots ?? [])
                  .filter((b) => skill.available_to.includes(b.id))
                  .map((b) => (
                    <div key={b.id} className="row">
                      <BotMark bot={b} size="l" />
                      <span className="x">{b.name}</span>
                      <Switch
                        on={skill.used_by.includes(b.id)}
                        label={`${b.name}会用「${skill.title}」`}
                        onChange={(on) => void give({ agentId: b.id, skillId: skill.id, on }).catch((e: unknown) => shell.failed(e))}
                      />
                    </div>
                  ))}
              </div>
            </>
          ) : null}
          <p className="path">
            <span>
              {authorOf(skill, bots, plugins)}
              {skill.author === "plugin" ? "，关掉插件就没有了" : ""}
            </span>
            <span className="mono">{skill.path}</span>
          </p>
        </EditableDoc>
      ) : (
        <div className="pb">{isError ? <p className="none">读不到它的步骤，文件可能已经不在了</p> : <span className="spin" />}</div>
      )}
    </>
  );
}
