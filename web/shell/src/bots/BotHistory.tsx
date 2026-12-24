import { useBotCommit, useBotHistory, useUndoBotChange } from "../api/bots";
import type { Agent } from "../api/types";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { PaneHead } from "../frame/Page";
import { DiffFiles } from "../ui/DiffFiles";
import { changesOfText } from "../ui/diff";
import { Button } from "../ui/controls";
import { ActorMark } from "../ui/marks";
import { Card, Section } from "../ui/rows";
import { daysAgo, shortWhen } from "../ui/when";
import { BotFrame, botPath } from "./BotFrame";

/** Every change of a Bot's files, to look at and to take back. */
export function BotHistory({ bot, commitId }: { bot: Agent; commitId?: string }) {
  const shell = useShell();
  const history = useBotHistory(bot.id).data?.items;
  const undo = useUndoBotChange();
  const open = (id: string) => {
    go(botPath(bot.id, "history", id));
    shell.pane.set(true);
  };
  const takeBack = async (id: string) => {
    try {
      await undo.mutateAsync({ id: bot.id, commitId: id });
      shell.toast("已撤销");
    } catch (error) {
      shell.failed(error, "撤销失败，该处已有更新的修改");
    }
  };
  return (
    <BotFrame
      bot={bot}
      tab="history"
      pane={commitId ? { id: commitId, body: <ChangePane bot={bot} commitId={commitId} /> } : null}
    >
      <Section title="变更记录" />
      <Card empty={history ? "暂无变更" : ""}>
        {(history ?? []).map((c, i) => (
          <div key={c.id} className="row plugrow">
            <button type="button" className="exp" aria-current={c.id === commitId || undefined} onClick={() => open(c.id)}>
              <ActorMark actor={c.author} size="l" />
              <span className="x">
                <span>{c.summary || c.message}</span>
                <small>
                  {c.author.name}，{daysAgo(c.at) === 0 ? "今天 " : ""}
                  {shortWhen(c.at)}
                </small>
              </span>
            </button>
            {i < history!.length - 1 ? (
              <Button kind="quiet" disabled={undo.isPending} onClick={() => void takeBack(c.id)}>
                撤销
              </Button>
            ) : null}
          </div>
        ))}
      </Card>
    </BotFrame>
  );
}

function ChangePane({ bot, commitId }: { bot: Agent; commitId: string }) {
  const { data, isError } = useBotCommit(bot.id, commitId);
  return (
    <>
      <PaneHead title={data ? data.summary || data.message : ""} back={() => go(botPath(bot.id, "history"))} />
      <div className="pb">
        {data ? <DiffFiles files={changesOfText(data.diff ?? "")} /> : isError ? <p className="none">变更不存在</p> : <span className="spin" />}
      </div>
    </>
  );
}
