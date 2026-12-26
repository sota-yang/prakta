import { Fragment, useMemo, useState, type ReactNode } from "react";
import { useSessionTrace, useTraceStep } from "../api/queries";
import { plainSummary, type ToolCall, type TraceStep } from "../api/types";
import { ToolDetails } from "../conversation/ToolStep";
import { toolTitle } from "../conversation/workSteps";
import { PaneHead } from "../frame/Page";
import { Icon } from "../icons";
import { tokensText } from "../settings/tokensText";
import { Button, cx } from "../ui/controls";
import { Markdown } from "../ui/Markdown";
import { ActorMark } from "../ui/marks";
import { clock, longDay } from "../ui/when";
import { TraceChart } from "./TraceChart";
import { TraceContext } from "./TraceContext";
import { tookText, traceTree, type TraceNode } from "./traceModel";

interface Reading {
  sessionId: string;
  /** Only failures are shown: what they are part of is open and holds nothing else. */
  failed: boolean;
  isOpen: (node: TraceNode) => boolean;
  toggle: (id: string) => void;
  onWorker: (sessionId: string) => void;
}

/** What a task did, model call by model call, and what each call had before it. */
export function TracePane({
  sessionId,
  working,
  back,
  onWorker,
}: {
  sessionId: string;
  working: boolean;
  back: () => void;
  onWorker: (sessionId: string) => void;
}) {
  const { data, isError } = useSessionTrace(sessionId, working);
  const [failed, setFailed] = useState(false);
  /** Rows turned from how they start out, by view. */
  const [turned, setTurned] = useState<ReadonlySet<string>>(new Set());
  const keyOf = (id: string) => `${failed ? "failed" : "all"} ${id}`;
  const nodes = useMemo(() => traceTree(data?.steps ?? [], failed), [data, failed]);
  const calls = useMemo(() => data?.steps.filter((s) => s.kind === "model") ?? [], [data]);
  const toggle = (id: string) =>
    setTurned((was) => {
      const now = new Set(was);
      if (!now.delete(keyOf(id))) now.add(keyOf(id));
      return now;
    });
  const pick = (id: string) => {
    setFailed(false);
    setTurned((was) => new Set(was).add(`all ${id}`));
    requestAnimationFrame(() => document.getElementById(rowId(id))?.scrollIntoView({ block: "start", behavior: "smooth" }));
  };
  const totals = data?.totals;
  return (
    <>
      <PaneHead title="执行过程" back={back}>
        {totals?.failed ? (
          <Button kind="quiet" on={failed} onClick={() => setFailed(!failed)}>
            只看失败
          </Button>
        ) : null}
      </PaneHead>
      <div className="pb">
        {!data || !totals ? (
          isError ? (
            <p className="none">加载失败，请稍后重试</p>
          ) : (
            <span className="spin" />
          )
        ) : !data.steps.length ? (
          <p className="none">暂无步骤</p>
        ) : (
          <>
            <dl className="sums">
              <Sum name="运行时长" value={tookText(totals.seconds)} />
              <Sum name="模型调用" value={`${totals.calls} 次`} />
              <Sum name="工具调用" value={`${totals.tools} 次`} />
              {totals.failed ? <Sum name="失败" value={`${totals.failed} 个`} bad /> : null}
              <Sum name="读取 tokens" value={tokensText(totals.tokens.input)} about={cachedShare(totals.tokens)} />
              <Sum name="输出 tokens" value={tokensText(totals.tokens.output)} />
            </dl>
            {calls.length > 1 ? <TraceChart calls={calls} onPick={pick} /> : null}
            <Rows nodes={nodes} reading={{ sessionId, failed, isOpen: (node) => (failed && node.failures > 0) !== turned.has(keyOf(node.step.id)), toggle, onWorker }} />
          </>
        )}
      </div>
    </>
  );
}

const rowId = (stepId: string) => `trace-${stepId}`;

const cachedShare = ({ input, cached }: { input: number; cached: number }) =>
  cached ? `缓存 ${Math.round((cached / Math.max(1, input)) * 100)}%` : undefined;

const Sum = ({ name, value, about, bad }: { name: string; value: string; about?: string; bad?: boolean }) => (
  <div>
    <dt>{name}</dt>
    <dd className={bad ? "bad" : undefined}>
      {value}
      {about ? <small> {about}</small> : null}
    </dd>
  </div>
);

const Rows = ({ nodes, reading }: { nodes: TraceNode[]; reading: Reading }) => (
  <ol className="trace">
    {nodes.map((node, i) => (
      <Fragment key={node.step.id}>
        {i && !node.step.parent && dayOf(node) !== dayOf(nodes[i - 1]!) ? <li className="day">{dayOf(node)}</li> : null}
        <li id={rowId(node.step.id)}>
          <Row node={node} reading={reading} />
        </li>
      </Fragment>
    ))}
  </ol>
);

const dayOf = ({ step }: TraceNode) => longDay(new Date(step.at));

function Row({ node, reading }: { node: TraceNode; reading: Reading }) {
  const { step } = node;
  const open = reading.isOpen(node);
  const Body = BODIES[step.kind];
  return (
    <>
      <button type="button" className={cx("trr", step.kind)} aria-expanded={open} onClick={() => reading.toggle(step.id)}>
        <Icon name="chev" />
        {step.parent ? null : <time>{clock(step.at)}</time>}
        <Title node={node} />
        <Facts node={node} />
      </button>
      {open ? (
        <div className="tru">
          {reading.failed && node.failures && step.state !== "failed" ? <Rows nodes={node.under} reading={reading} /> : <Body node={node} reading={reading} />}
        </div>
      ) : null}
    </>
  );
}

/** More than any row is wide. */
const LINE = 200;

function Title({ node }: { node: TraceNode }): ReactNode {
  const { step } = node;
  if (step.kind === "model")
    return (
      <span className="x el">
        <b>第 {node.number} 次调用</b> {plainSummary(step.text, LINE) || (step.state === "running" ? "" : usedIn(node))}
      </span>
    );
  if (step.kind === "tool")
    return (
      <span className="x el mono">
        <b>{toolTitle(step.name)}</b> {step.text}
      </span>
    );
  if (step.kind === "worker" && step.actor)
    return (
      <>
        <ActorMark actor={step.actor} />
        <span className="x el">
          <b>{step.actor.name}</b> {step.name}
        </span>
      </>
    );
  if (step.kind === "message" && step.actor)
    return (
      <>
        <ActorMark actor={step.actor} />
        <span className="x el">
          <b>{step.actor.name}</b> {plainSummary(step.text, LINE)}
        </span>
      </>
    );
  return (
    <span className="x el">
      <b>{OTHERS[step.kind as keyof typeof OTHERS]}</b> {plainSummary(step.text, LINE)}
    </span>
  );
}

const OTHERS = { ask: "待确认", output: "产物", summary: "上文已总结", note: "提示", thought: "思考", message: "消息", worker: "Worker" };

/** The tools a call without words made: `Bash、Read`. */
const usedIn = (node: TraceNode) => [...new Set(node.under.filter((n) => n.step.kind === "tool").map((n) => toolTitle(n.step.name)))].slice(0, 4).join("、") || "没有回复";

function Facts({ node }: { node: TraceNode }) {
  const { step } = node;
  const failed = step.state === "failed";
  return (
    <span className="facts">
      {failed ? <span className="bad">失败</span> : node.failures ? <span className="bad">{node.failures} 个失败</span> : null}
      {step.state === "running" ? <span className="run" role="img" aria-label="进行中" /> : null}
      {step.kind === "message" || (step.seconds ?? 0) < 0.05 ? null : <span>{tookText(step.seconds)}</span>}
      {step.tokens && step.kind !== "summary" ? <span title="读取的 tokens">{tokensText(step.tokens.input)}</span> : null}
    </span>
  );
}

type Body = (props: { node: TraceNode; reading: Reading }) => ReactNode;

/** A call's context, its reply, then the tools it called. */
const ModelBody: Body = ({ node, reading }) => {
  const { step } = node;
  return (
    <>
      <Fold title="上下文">
        <TraceContext sessionId={reading.sessionId} stepId={step.id} />
      </Fold>
      {step.state === "running" ? null : (
        <Fold title={step.state === "failed" ? "失败原因" : "思考和回复"}>
          <Said stepId={step.id} reading={reading} />
        </Fold>
      )}
      {node.under.length ? <Rows nodes={node.under} reading={reading} /> : null}
    </>
  );
};

const ToolBody: Body = ({ node, reading }) => {
  const { step } = node;
  const { data, isError } = useTraceStep(reading.sessionId, step);
  if (!data) return <Fetching failed={isError} />;
  const status = step.state === "failed" ? "error" : step.state === "running" ? "running" : "completed";
  const call: ToolCall = { name: step.name, arg: data.text, input: data.input ?? {}, result: data.output, status };
  return (
    <>
      <ToolDetails call={call} />
      {node.under.length ? <Rows nodes={node.under} reading={reading} /> : null}
    </>
  );
};

const WorkerBody: Body = ({ node, reading }) => (
  <>
    {node.step.session_id && node.step.session_id !== reading.sessionId ? (
      <button type="button" className="tx" onClick={() => reading.onWorker(node.step.session_id!)}>
        打开 Worker 的对话
      </button>
    ) : null}
    {node.step.state === "failed" ? <Said stepId={node.step.id} reading={reading} step={node.step} /> : null}
    <Rows nodes={node.under} reading={reading} />
  </>
);

const TextBody: Body = ({ node, reading }) => <Said stepId={node.step.id} reading={reading} step={node.step} />;

const BODIES: Record<TraceStep["kind"], Body> = {
  model: ModelBody,
  tool: ToolBody,
  worker: WorkerBody,
  message: TextBody,
  thought: TextBody,
  ask: TextBody,
  output: TextBody,
  summary: TextBody,
  note: TextBody,
};

/** The whole text of a step, with what was thought before it and what was answered. */
function Said({ stepId, reading, step }: { stepId: string; reading: Reading; step?: TraceStep }) {
  const { data, isError } = useTraceStep(reading.sessionId, step ?? { id: stepId, state: "done" });
  if (!data) return <Fetching failed={isError} />;
  return (
    <>
      {data.thoughts ? <p className="thought">{data.thoughts}</p> : null}
      {data.text ? data.state === "failed" ? <p className="bad">{data.text}</p> : <Markdown text={data.text} /> : null}
      {data.output && data.kind === "ask" ? <p>答复：{data.output}</p> : null}
      {data.thoughts || data.text || data.output ? null : <p className="none">没有文字，只调用了工具</p>}
    </>
  );
}

const Fetching = ({ failed }: { failed: boolean }) => (failed ? <p className="none">加载失败</p> : <span className="spin" />);

/** Something about a call that is fetched only when it is opened. */
function Fold({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" className="trr" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="chev" />
        <span className="x">{title}</span>
      </button>
      {open ? <div className="tru">{children}</div> : null}
    </div>
  );
}
