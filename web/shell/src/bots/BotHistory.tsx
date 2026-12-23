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
      shell.toast("退回了，这次退回也记在这里");
    } catch (error) {
      shell.failed(error, "退不回去：后来又改过同一处了");
    }
  };
  return (
    <BotFrame
      bot={bot}
      tab="history"
      pane={commitId ? { id: commitId, body: <ChangePane bot={bot} commitId={commitId} /> } : null}
    >
      <Section title="改过什么" about="谁改的都记着，随时能退回" />
      <Card empty={history ? "还没有改动" : ""}>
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
                退回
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
        {data ? <DiffFiles files={changesOfText(data.diff ?? "")} /> : isError ? <p className="none">找不到这次改动了</p> : <span className="spin" />}
      </div>
    </>
  );
}
