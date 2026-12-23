import { useOpenAsks, useOverview, useTree } from "../api/queries";
import { useFollowedTasks, useTaskList } from "../api/tasks";
import { AskStack } from "../asks/AskStack";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Page } from "../frame/Page";
import { Icon } from "../icons";
import { useShownViews } from "../plugins/useShownViews";
import { Widget } from "../plugins/Widget";
import { NewTaskBox } from "../tasks/NewTaskBox";
import { byUrgency, useTaskLine } from "../tasks/progress";
import { TaskLine } from "../tasks/TaskLine";
import { Button, IconButton } from "../ui/controls";
import { BotMark, PluginMark } from "../ui/marks";
import { useSlidingRows } from "../ui/movement";
import { Card, Hero, Section } from "../ui/rows";
import { daysAgo, longDay } from "../ui/when";

const DONE_SHOWN = 5;

/** What needs the owner, what is being done and what came of it. */
export function TodayPage() {
  const shell = useShell();
  const asks = useOpenAsks().data?.items;
  const followed = useFollowedTasks().data?.items;
  const finished = useTaskList({ state: "done", limit: 20 }).data?.pages[0]?.items;
  const chats = useOverview().data?.conversations_today.filter((c) => c.with_others);
  const tree = useTree().data;
  const line = useTaskLine();
  const views = useShownViews();
  const rows = useSlidingRows<HTMLDivElement>();
  const widgets = views.at("home");

  const running = (followed ?? []).filter((t) => t.state === "running").sort(byUrgency);
  const unseen = (followed ?? []).filter((t) => t.state === "done" && !t.seen && !t.archived);
  const today = (finished ?? []).filter((t) => t.done_at && daysAgo(t.done_at) === 0);
  const done = [...new Map([...unseen, ...today].map((t) => [t.id, t])).values()].sort((a, b) =>
    (b.done_at ?? b.updated_at).localeCompare(a.done_at ?? a.updated_at),
  );
  const facts = [
    running.length ? `${running.length} 件在做` : "手上没有在做的",
    today.length ? `今天做完 ${today.length} 件` : "",
  ].filter(Boolean);

  const choose = (at: HTMLElement) =>
    shell.menu(
      at,
      (views.views ?? [])
        .filter((v) => v.places.includes("home"))
        .map((v) => {
          const on = views.shown(v.id, "home");
          return {
            label: v.title,
            detail: v.plugin_name,
            icon: <PluginMark icon={v.icon} id={v.plugin_id} />,
            on,
            run: () => views.show(v.id, "home", !on),
          };
        }),
      { heading: "这一页显示哪些" },
    );

  return (
    <Page>
      <div className="page wide" ref={rows}>
        <Hero
          big
          title={asks?.length ? `有 ${asks.length} 件事等你定` : asks ? "没有等你的事" : "今天"}
          about={`${longDay()}。${followed ? `${facts.join("，")}。` : ""}`}
        >
          {(views.views ?? []).some((v) => v.places.includes("home")) ? (
            <IconButton icon="sliders" label="这一页显示哪些" aria-haspopup="menu" onClick={(e) => choose(e.currentTarget)} />
          ) : null}
        </Hero>
        <NewTaskBox label="要做什么，直接说" rows={2} autoFocus={!shell.phone} />
        <div className={widgets.length ? "cols" : undefined}>
          <div>
            {asks?.length ? (
              <Section
                title="等你定"
                right={
                  asks.length > 1 ? (
                    <Button kind="quiet" onClick={() => go("focus")}>
                      一件一件处理
                    </Button>
                  ) : null
                }
              >
                <AskStack asks={asks} />
              </Section>
            ) : null}
            {running.length || chats?.length ? (
              <Section title="正在做">
                <Card>
                  {running.map((t) => (
                    <TaskLine key={t.id} task={t} line={line} />
                  ))}
                  {(chats ?? []).map((c) => {
                    const bot = tree?.agents.find((a) => a.agent.id === c.actor.id)?.agent;
                    return (
                      <button key={c.actor.id} type="button" className="line tr" onClick={() => go(path("b", c.actor.id, "talk"))}>
                        <span className="okt">
                          <Icon name="headset" />
                        </span>
                        <span className="x">
                          <span>{c.actor.name} 在回消息</span>
                          <small>{[`今天 ${c.with_others} 个对话`, c.sub].filter(Boolean).join("，")}</small>
                        </span>
                        <BotMark bot={bot} />
                        <span className="mut d">今天</span>
                      </button>
                    );
                  })}
                </Card>
              </Section>
            ) : null}
            {done.length ? (
              <Section title="做完的">
                <Card>
                  {done.slice(0, DONE_SHOWN).map((t) => (
                    <TaskLine key={t.id} task={t} line={line} />
                  ))}
                </Card>
                {done.length > DONE_SHOWN ? (
                  <button type="button" className="more" onClick={() => go("tasks/done")}>
                    还有 {done.length - DONE_SHOWN} 件
                  </button>
                ) : null}
              </Section>
            ) : null}
          </div>
          {widgets.length ? (
            <div className="widgets">
              {widgets.map((v) => (
                <Widget key={v.id} view={v} place="home" />
              ))}
            </div>
          ) : null}
        </div>
      </div>
    </Page>
  );
}
