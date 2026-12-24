import { useAgents, usePlugins } from "../api/queries";
import type { Skill } from "../api/types";
import { go, path } from "../frame/route";
import { BotMark } from "../ui/marks";
import { authorOf, SkillMark } from "./marks";

/** Skills as lines of a card: who wrote each, and who uses it. Prakta's own stands among plugins, so it says what it is. */
export function SkillRows({ skills }: { skills: readonly Skill[] }) {
  const bots = useAgents().data?.items;
  const plugins = usePlugins().data?.items;
  return skills.map((s) => (
    <button key={s.id} type="button" className="line tr" onClick={() => go(path("skills", s.id))}>
      <SkillMark skill={s} bots={bots} plugins={plugins} />
      <span className="x">
        <span className="el">{s.title}</span>
        <small className="el">{s.description}</small>
      </span>
      <span className="mut pj">{s.author === "prakta" ? "技能" : authorOf(s, bots, plugins)}</span>
      <span className="who">
        {bots && s.used_by.length === bots.length ? (
          <span className="mut">所有 Bot</span>
        ) : s.used_by.length ? (
          bots?.filter((b) => s.used_by.includes(b.id)).map((b) => <BotMark key={b.id} bot={b} />)
        ) : (
          <span className="mut">未使用</span>
        )}
      </span>
    </button>
  ));
}
