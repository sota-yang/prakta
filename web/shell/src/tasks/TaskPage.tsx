import { useEffect, useMemo, useState } from "react";
import { useOutputs } from "../api/outputs";
import { useSessionViews } from "../api/plugins";
import { useAgents, useSession } from "../api/queries";
import { useSessionMemories } from "../api/memories";
import { useTask, useUpdateTask } from "../api/tasks";
import type { Task } from "../api/types";
import { Conversation } from "../conversation/Conversation";
import type { OpenBeside } from "../conversation/Thread";
import { Page, PageWho, type PaneSpec } from "../frame/Page";
import { setParam, useRoute } from "../frame/route";
import { useShell } from "../frame/shell";
import { usePageVisible } from "../hooks/usePageVisible";
import { MemoryPane } from "../memories/MemoryPane";
import { SessionModel } from "../models/SessionModel";
import { OutputPane } from "../outputs/OutputPane";
import { useShownViews } from "../plugins/useShownViews";
import { IconButton } from "../ui/controls";
import { BotMark } from "../ui/marks";
import { OverviewPane } from "./OverviewPane";
import { TracePane } from "./TracePane";
import { useTaskMenu } from "./useTaskMenu";
import { WorkerPane } from "./WorkerPane";

/** One task: its conversation, and beside it what came of it. */
export function TaskPage({ taskId }: { taskId: string }) {
  const { data: task, isError } = useTask(taskId);
  if (!task) {
    return (
      <Page>
        {isError ? <p className="none pad">任务不存在</p> : null}
      </Page>
    );
  }
  return <OpenTask task={task} />;
}

function OpenTask({ task }: { task: Task }) {
  const shell = useShell();
  const session = useSession(task.id).data;
  const bot = useAgents().data?.items.find((b) => b.id === task.bot_id);
  const menu = useTaskMenu();
  const update = useUpdateTask().mutate;
  const visible = usePageVisible();
  useEffect(() => {
    if (visible && task.state === "done" && !task.seen) update({ id: task.id, seen: true });
  }, [task.id, task.seen, task.state, update, visible]);

  const setPane = shell.pane.set;
  const open = useMemo<OpenBeside>(() => {
    const show = (what: string) => {
      // First, so that where it is a step of its own, that step has the new address.
      setPane(true);
      setParam("open", what);
    };
    return {
      output: (id) => show(`o:${id}`),
      worker: (id) => show(`w:${id}`),
      overview: () => show("all"),
    };
  }, [setPane]);
  const { pane, worker } = useTaskPane(task, open);

  return (
    <Page
      head={<PageWho mark={<BotMark bot={bot} />} name={task.title} about={[bot?.name, task.project_id].filter(Boolean).join("，")} />}
      actions={
        <IconButton icon="more" label="更多操作" aria-haspopup="menu" onClick={(e) => menu(task, e.currentTarget)} />
      }
      pane={pane}
      scroll={false}
    >
      <Conversation
        sessionId={task.id}
        taskId={task.id}
        askedBeside={shell.pane.open ? worker : undefined}
        open={open}
        label={task.state === "done" ? "输入后续要求" : "输入补充说明"}
        model={session ? <SessionModel session={session} /> : null}
      />
    </Page>
  );
}

/** What stands beside a task: what was opened, else its only result, else how it is going. */
function useTaskPane(task: Task, open: OpenBeside): { pane: PaneSpec | null; worker?: string } {
  const asked = useRoute().params.get("open") ?? "";
  const [full, setFull] = useState(false);
  const outputs = useOutputs(task.id).data?.items;
  const offered = useSessionViews(task.id).data?.items;
  const used = useSessionMemories(task.id).data?.items;
  const shown = useShownViews().shown;
  const views = (offered ?? []).filter((v) => shown(v.id, "side"));
  const [kind, id = ""] = [asked.split(":")[0], asked.split(/:(.*)/s)[1]];
  const back = () => setParam("open", "all");

  if (kind === "w" && id) return { worker: id, pane: { id: asked, body: <WorkerPane sessionId={id} open={open} back={back} /> } };
  if (kind === "trace") return { pane: { id: asked, wide: true, body: <TracePane key={task.id} sessionId={task.id} working={task.state !== "done"} back={back} onWorker={(w) => setParam("open", `w:${w}`)} /> } };
  if (kind === "mem" && id) {
    const [agentId = "", file = ""] = id.split(/\/(.*)/s);
    return { pane: { id: asked, body: <MemoryPane agentId={agentId} file={file} back={back} /> } };
  }
  const only = task.outputs.length === 1 && !task.workers.length ? outputs?.find((o) => o.id === task.outputs[0]!.id) : undefined;
  const readable = only && only.kind !== "changes" && (only.kind !== "file" || only.opener) ? only.id : undefined;
  const output = kind === "o" ? id : asked === "all" ? undefined : readable;
  if (output) {
    return {
      pane: {
        id: `o:${output}`,
        wide: true,
        full,
        body: <OutputPane key={output} outputId={output} back={back} full={full} onFull={setFull} onEdit={() => setParam("open", `o:${output}`)} />,
      },
    };
  }
  if (!task.outputs.length && !task.workers.length && !views.length && !used?.length) return { pane: null };
  return {
    pane: {
      id: "all",
      body: <OverviewPane task={task} outputs={outputs} views={views} onOpen={(what) => setParam("open", what)} />,
    },
  };
}
