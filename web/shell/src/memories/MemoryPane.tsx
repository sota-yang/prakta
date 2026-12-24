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
        <PaneHead title={isError ? "无法打开" : ""} back={back} />
        <div className="pb">{isError ? <p className="none">记忆不存在</p> : <span className="spin" />}</div>
      </>
    );
  }
  const written = memory.uses.find((u) => u.how === "written");

  const shareIt = async () => {
    const done = await shell.ask({
      title: "添加到个人资料",
      note: "所有 Bot 均可读取，原记忆将删除。",
      fields: [{ key: "line", title: "内容", type: "text", required: true }],
      values: { line: memory.about || memory.title },
      confirm: "添加",
      submit: async ({ line }) => {
        await share.mutateAsync({ agentId, file, line: String(line).trim().replace(/\s*\n\s*/g, " ") });
        shell.toast("已添加到个人资料");
      },
    });
    if (done) back();
  };
  const forgetIt = async () => {
    try {
      await forget.mutateAsync({ agentId, files: [file] });
      back();
      shell.toast("已删除，可在变更记录中恢复");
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
              添加到个人资料
            </Button>
            <Button kind="quiet" className="danger" busy={forget.isPending} onClick={() => void forgetIt()}>
              删除
            </Button>
          </>
        }
      >
        <dl className="goal small">
          {written ? (
            <>
              <dt>来源</dt>
              <dd>
                {shortWhen(written.at)}，「{written.title}」
              </dd>
            </>
          ) : null}
          <dt>最近使用</dt>
          <dd>{memory.last_used_at ? longAgo(memory.last_used_at) : "未使用"}</dd>
          <dt>文件</dt>
          <dd className="mono">{memory.path}</dd>
        </dl>
      </EditableDoc>
    </>
  );
}
