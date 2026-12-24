import { useOpenAsks, useOverview, useTree } from "../api/queries";
import { useFollowedTasks } from "../api/tasks";
import { AskStack } from "../asks/AskStack";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Page } from "../frame/Page";
import { Icon } from "../icons";
import { useShownViews } from "../plugins/useShownViews";
import { Widget } from "../plugins/Widget";
import { NewTaskBox } from "../tasks/NewTaskBox";
import { byStart, useTaskLine } from "../tasks/progress";
import { TaskLine } from "../tasks/TaskLine";
import { Button, IconButton } from "../ui/controls";
import { BotMark, PluginMark } from "../ui/marks";
import { useSlidingRows } from "../ui/movement";
import { Card, Hero, Section } from "../ui/rows";
import { daysAgo, longDay } from "../ui/when";

const DONE_SHOWN = 8;

/** What needs the owner, what runs and what came of it today. */
export function TodayPage() {
  const shell = useShell();
  const asks = useOpenAsks().data?.items;
  const followed = useFollowedTasks().data?.items;
  const chats = useOverview().data?.conversations_today.filter((c) => c.with_others);
  const tree = useTree().data;
  const line = useTaskLine();
  const views = useShownViews();
  const rows = useSlidingRows<HTMLDivElement>();
  const widgets = views.at("home");

  const running = (followed ?? []).filter((t) => t.state === "running").sort(byStart);
  const done = (followed ?? [])
    .filter((t) => t.state === "done" && !t.archived && t.done_at && daysAgo(t.done_at) === 0)
    .sort((a, b) => b.done_at!.localeCompare(a.done_at!));

  const listed = [asks, running, chats, done].some((list) => list?.length);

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
      { heading: "显示的插件视图" },
    );

  return (
    <Page>
      <div className="page wide" ref={rows}>
        <Hero
          big
          title={
            <span className="counts">
              <Count label="待确认" of={asks?.length} />
              <Count label="运行中" of={followed && running.length} />
              <Count label="今日已完成" of={followed && done.length} />
            </span>
          }
          about={longDay()}
        >
          {(views.views ?? []).some((v) => v.places.includes("home")) ? (
            <IconButton icon="sliders" label="选择插件视图" aria-haspopup="menu" onClick={(e) => choose(e.currentTarget)} />
          ) : null}
        </Hero>
        <NewTaskBox label="描述任务" rows={2} autoFocus={!shell.phone} />
        <div className={widgets.length && listed ? "cols" : undefined}>
          <div>
            {asks?.length ? (
              <Section
                title="待确认"
                right={
                  asks.length > 1 ? (
                    <Button kind="quiet" onClick={() => go("focus")}>
                      逐个处理
                    </Button>
                  ) : null
                }
              >
                <AskStack asks={asks} />
              </Section>
            ) : null}
            {running.length ? (
              <Section title="运行中">
                <Card>
                  {running.map((t) => (
                    <TaskLine key={t.id} task={t} line={line} />
                  ))}
                </Card>
              </Section>
            ) : null}
            {chats?.length ? (
              <Section title="今日会话">
                <Card>
                  {chats.map((c) => {
                    const bot = tree?.agents.find((a) => a.agent.id === c.actor.id)?.agent;
                    return (
                      <button key={c.actor.id} type="button" className="line tr" onClick={() => go(path("b", c.actor.id, "talk"))}>
                        <span className="okt">
                          <Icon name="headset" />
                        </span>
                        <span className="x">
                          <span>{c.actor.name}</span>
                          <small>{[`${c.with_others} 个会话`, c.sub].filter(Boolean).join("，")}</small>
                        </span>
                        <BotMark bot={bot} />
                      </button>
                    );
                  })}
                </Card>
              </Section>
            ) : null}
            {done.length ? (
              <Section title="今日已完成">
                <Card>
                  {done.slice(0, DONE_SHOWN).map((t) => (
                    <TaskLine key={t.id} task={t} line={line} />
                  ))}
                </Card>
                {done.length > DONE_SHOWN ? (
                  <button type="button" className="more" onClick={() => go("tasks/done")}>
                    查看全部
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

function Count({ label, of }: { label: string; of: number | undefined }) {
  return (
    <span className={of ? undefined : "zero"}>
      {label} <b>{of ?? "–"}</b>
    </span>
  );
}
