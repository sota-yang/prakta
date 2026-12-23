import { useForgetMemories, useMemory, useSaveMemory, useShareMemory } from "../api/memories";
import { PaneHead } from "../frame/Page";
import { useShell } from "../frame/shell";
import { Button } from "../ui/controls";
import { EditableDoc } from "../ui/EditableDoc";
import { daysAgo, shortWhen } from "../ui/when";

/** `今天`, `3 天前`, `2 个月前` */
export function longAgo(at: string): string {
  const days = daysAgo(at);
  if (days <= 0) return "今天";
  if (days === 1) return "昨天";
  return days < 30 ? `${days} 天前` : `${Math.round(days / 30)} 个月前`;
}

/** One thing a Bot remembers: where it comes from, and the text to correct. */
export function MemoryPane({ agentId, file, back }: { agentId: string; file: string; back: () => void }) {
  const shell = useShell();
  const { data: memory, isError } = useMemory(agentId, file);
  const save = useSaveMemory().mutateAsync;
  const share = useShareMemory();
  const forget = useForgetMemories();
  if (!memory) {
    return (
      <>
        <PaneHead title={isError ? "找不到了" : ""} back={back} />
        <div className="pb">{isError ? <p className="none">它可能已经忘掉了</p> : <span className="spin" />}</div>
      </>
    );
  }
  const written = memory.uses.find((u) => u.how === "written");

  const shareIt = async () => {
    const filled = await shell.ask({
      title: "让所有 Bot 都知道",
      note: "写进「关于你」，每个 Bot 每次开口前都会读。这条记忆就不用再留着了。",
      fields: [{ key: "line", title: "写成一句话", type: "text", required: true }],
      values: { line: memory.about || memory.title },
      confirm: "写进去",
    });
    if (!filled) return;
    try {
      await share.mutateAsync({ agentId, file, line: String(filled.line).trim().replace(/\s*\n\s*/g, " ") });
      back();
      shell.toast("写进「关于你」了，所有 Bot 都知道");
    } catch (error) {
      shell.failed(error);
    }
  };
  const forgetIt = async () => {
    try {
      await forget.mutateAsync({ agentId, files: [file] });
      back();
      shell.toast("忘掉了，在它的改动记录里能找回来");
    } catch (error) {
      shell.failed(error);
    }
  };
  return (
    <>
      <PaneHead title={memory.title} back={back} />
      <EditableDoc
        text={memory.text}
        name={file}
        onSave={(text) => save({ agentId, file, text })}
        acts={
          <>
            <Button busy={share.isPending} onClick={() => void shareIt()}>
              让所有 Bot 都知道
            </Button>
            <Button kind="quiet" className="danger" busy={forget.isPending} onClick={() => void forgetIt()}>
              忘掉
            </Button>
          </>
        }
      >
        <dl className="goal small">
          {written ? (
            <>
              <dt>怎么来的</dt>
              <dd>
                {shortWhen(written.at)}，来自「{written.title}」
              </dd>
            </>
          ) : null}
          <dt>上次用到</dt>
          <dd>{memory.last_used_at ? longAgo(memory.last_used_at) : "记下来以后还没用到"}</dd>
          <dt>文件</dt>
          <dd className="mono">{memory.path}</dd>
        </dl>
      </EditableDoc>
    </>
  );
}
