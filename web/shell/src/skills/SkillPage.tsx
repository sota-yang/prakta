import type { MouseEvent } from "react";
import { useAgents, usePlugins, useSkillFile, useSkills } from "../api/queries";
import { useDeleteSkill, useSaveSkill, useSetBotSkill } from "../api/skills";
import type { Skill } from "../api/types";
import { Page } from "../frame/Page";
import { go, path, useRoute } from "../frame/route";
import { useShell } from "../frame/shell";
import { WayBack } from "../frame/WayBack";
import { setupPane } from "../setup/SetupPane";
import { useOpenSetup } from "../setup/useStartSetup";
import { Button, Switch } from "../ui/controls";
import { EditableDoc } from "../ui/EditableDoc";
import { FileTree, treeOf } from "../ui/FileTree";
import { BotMark } from "../ui/marks";
import { Card, Hero, Row, Section } from "../ui/rows";
import { authorOf, SkillMark } from "./marks";

const MAIN = "SKILL.md";

/** A skill's first file without the `---` lines and the title, which stand above it on the page. */
const withoutHead = (content: string) => content.replace(/^(---\r?\n[\s\S]*?\r?\n---\r?\n?)?(\s*# .*\n+)?/, "");

/** The file of the same skill a link in `file` leads to; none for an address on the web. */
export function linkedFile(file: string, href: string): string | null {
  if (/^([a-z][\w+.-]*:|[#/])/i.test(href)) return null;
  return decodeURIComponent(new URL(href, `http://skill/${file}`).pathname.slice(1));
}

/** One skill: its files, and the Bots that use it. */
export function SkillPage({ skillId, file }: { skillId: string; file?: string }) {
  const { data, isError } = useSkills();
  const skill = data?.items.find((s) => s.id === skillId);
  return (
    <Page head={<WayBack to="plugins" label="插件" />} pane={skill && !skill.read_only ? setupPane("skill", skillId) : null}>
      <div className="page mid" key={skillId}>
        {skill ? <OneSkill skill={skill} file={file} /> : data || isError ? <p className="none pad">技能不存在</p> : null}
      </div>
    </Page>
  );
}

function OneSkill({ skill, file = MAIN }: { skill: Skill; file?: string }) {
  const shell = useShell();
  const openSetup = useOpenSetup();
  const bots = useAgents().data?.items;
  const plugins = usePlugins().data?.items;
  const remove = useDeleteSkill().mutateAsync;
  const give = useSetBotSkill().mutateAsync;
  const erase = async () => {
    if (!(await shell.ask({ title: `删除「${skill.title}」？`, confirm: "删除", danger: true }))) return;
    try {
      await remove(skill.id);
      go("plugins", { replace: true });
    } catch (error) {
      shell.failed(error, "删除失败，请重试");
    }
  };
  return (
    <>
      <Hero icon={<SkillMark skill={skill} bots={bots} plugins={plugins} />} title={skill.title} about={skill.description}>
        {skill.read_only ? null : (
          <Button size="md" onClick={openSetup}>
            让主 Bot 配置
          </Button>
        )}
      </Hero>
      <Files skill={skill} file={file} by={authorOf(skill, bots, plugins)} />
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

/** What is in its folder, and the one file that is read. */
function Files({ skill, file, by }: { skill: Skill; file: string; by: string }) {
  const from = useRoute().params.get("from");
  const { data, isError } = useSkillFile(skill.id, file);
  const save = useSaveSkill().mutateAsync;
  const others = (skill.files ?? []).map((f) => f.path).filter((p) => p !== MAIN);
  // One step for the whole skill: going back leaves it, whatever was read.
  const open = (to: string) =>
    go(`${to === MAIN ? path("skills", skill.id) : path("skills", skill.id, to)}${from === null ? "" : `?from=${encodeURIComponent(from)}`}`, { replace: true });
  const follow = (e: MouseEvent) => {
    const href = (e.target as Element).closest("a")?.getAttribute("href");
    const to = href ? linkedFile(file, href) : null;
    if (to === null) return;
    e.preventDefault();
    if (to === MAIN || others.includes(to)) open(to);
  };
  return (
    <div className="skf">
      {others.length ? (
        <nav aria-label="文件">
          <FileTree nodes={treeOf([MAIN, ...others])} current={file} unfolded onOpen={open} />
        </nav>
      ) : null}
      <article className="paper" onClick={follow}>
        {data ? (
          <EditableDoc
            key={file}
            text={data.content}
            shown={file === MAIN ? withoutHead(data.content) : data.content}
            name={file}
            onSave={skill.read_only ? undefined : (content) => save({ skillId: skill.id, path: file, content })}
          />
        ) : isError ? (
          <p className="none">无法预览，文件可能不是文本</p>
        ) : null}
        <footer>
          <span>{by}</span>
          <span className="mono">{skill.path.slice(0, -MAIN.length) + file}</span>
        </footer>
      </article>
    </div>
  );
}
