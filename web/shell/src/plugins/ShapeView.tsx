// The one place that draws what plugins hand over, the same on 今天, on a page
// of its own, beside a conversation and in it.
import { useState, type ReactNode } from "react";
import { useRunningActions } from "../api/plugins";
import type { Shape, ShapeAgenda, ShapeButton, ShapeFileNode, ShapeForm, ShapeRow, ShapeTone } from "../api/types";
import { PagesView } from "../outputs/PagesView";
import { Icon } from "../icons";
import { Button, cx } from "../ui/controls";
import { changesOfPatch } from "../ui/diff";
import { DiffFiles } from "../ui/DiffFiles";
import { ErrorBoundary } from "../ui/ErrorBoundary";
import { FieldRow, initialValues, missingFields, type Field } from "../ui/fields";
import { Markdown } from "../ui/Markdown";
import { useStartAction } from "./useStartAction";

const TONES: Record<ShapeTone, string> = { "": "", good: "ok", wait: "wait", bad: "err" };

/** A web address or a page of Prakta; a plugin cannot put a script behind a row. */
function linkTo(href: string | undefined): { href: string; target?: string; rel?: string } | undefined {
  if (href?.startsWith("#/")) return { href };
  return href && /^https?:\/\//i.test(href) ? { href, target: "_blank", rel: "noreferrer" } : undefined;
}

interface ShapeViewProps {
  shape: Shape;
  /** The conversation its actions belong to. */
  sessionId?: string;
  /** Opens a row beside the page; without it a row unfolds where it is. */
  onOpenRow?: (index: number) => void;
  openRow?: number;
  /** The first action is what this is about. */
  lead?: boolean;
}

export function ShapeView(props: ShapeViewProps) {
  return (
    <ErrorBoundary of={props.shape} instead={<p className="none pad">它给的内容显示不了</p>}>
      <Drawn {...props} />
    </ErrorBoundary>
  );
}

function Drawn({ shape, sessionId, onOpenRow, openRow, lead }: ShapeViewProps) {
  const foot = <ShapeButtons buttons={"actions" in shape ? shape.actions : undefined} sessionId={sessionId} lead={lead} />;
  switch (shape.type) {
    case "rows":
      return (
        <>
          <div className="vlist">
            {shape.rows.length ? null : <p className="none pad">没有内容</p>}
            {shape.rows.map((r, i) => (
              <RowView
                key={i}
                row={r}
                sessionId={sessionId}
                current={openRow === i}
                onOpen={onOpenRow && (r.body || r.actions?.length) ? () => onOpenRow(i) : undefined}
              />
            ))}
          </div>
          {foot}
        </>
      );
    case "number":
      return (
        <div className="vnums">
          <div>
            <b>{shape.value.toLocaleString()}</b>
            <span>{shape.label}</span>
            <small>{shape.delta}</small>
          </div>
        </div>
      );
    case "metrics":
      return (
        <>
          <div className="vnums">
            {shape.items.map((m, i) => (
              <div key={i}>
                <b className={cx("side", m.tone && TONES[m.tone])}>{m.value}</b>
                <span>{m.label}</span>
                <small>{m.delta}</small>
              </div>
            ))}
          </div>
          {foot}
        </>
      );
    case "facts":
      return (
        <>
          <dl className="vfacts">
            {shape.items.map((f, i) => {
              const link = linkTo(f.href);
              return [
                <dt key={`${i}?`}>{f.label}</dt>,
                <dd key={i} className={f.tone ? TONES[f.tone] : undefined}>
                  {link ? (
                    <a {...link}>
                      {f.value}
                    </a>
                  ) : (
                    f.value
                  )}
                </dd>,
              ];
            })}
          </dl>
          {foot}
        </>
      );
    case "agenda":
      return (
        <>
          <AgendaView agenda={shape} />
          {foot}
        </>
      );
    case "markdown":
      return (
        <>
          <div className="vtext">
            <Markdown text={shape.text} />
          </div>
          {foot}
        </>
      );
    case "diff":
      return (
        <div className="vtext">
          <DiffFiles files={shape.files.map(changesOfPatch)} />
        </div>
      );
    case "file_tree":
      return (
        <div className="vtext">
          <FileNodes nodes={shape.nodes} />
        </div>
      );
    case "url": {
      const link = linkTo(shape.url);
      return link ? (
        <div className="vtext">
          <a {...link}>
            {shape.title || shape.url}
          </a>
        </div>
      ) : null;
    }
    case "pages":
      return <PagesView shape={shape} />;
    case "form":
      return <FormView form={shape} sessionId={sessionId} />;
  }
}

/** What can be done with something a plugin showed. */
function ShapeButtons({
  buttons,
  sessionId,
  lead,
  plain,
}: {
  buttons: readonly ShapeButton[] | undefined;
  sessionId?: string;
  lead?: boolean;
  /** Without the padding of a widget's foot. */
  plain?: boolean;
}) {
  const { actions, start } = useStartAction();
  const [busy, setBusy] = useState<number | null>(null);
  const running = useRunningActions();
  const shown = (buttons ?? []).filter((b) => actions?.some((a) => a.id === b.action));
  if (!shown.length) return null;
  const list: ReactNode = shown.map((b, i) => (
    <Button
      key={i}
      kind={lead && !i ? "pri" : "plain"}
      busy={busy === i || running(b.action, b.input)}
      disabled={busy !== null}
      onClick={() => {
        setBusy(i);
        void start(b, sessionId).finally(() => setBusy(null));
      }}
    >
      {b.label || actions!.find((a) => a.id === b.action)!.title}
    </Button>
  ));
  return <div className={cx("acts", plain && "plain")}>{list}</div>;
}

function RowView({
  row,
  sessionId,
  current,
  onOpen,
}: {
  row: ShapeRow;
  sessionId?: string;
  current: boolean;
  onOpen?: () => void;
}) {
  const [unfolded, setUnfolded] = useState(false);
  const link = linkTo(row.href);
  const more = !!row.body || !!row.actions?.length;
  const inner = (
    <>
      <span className="x">
        <span className="el">{row.text}</span>
        {row.sub ? <small className="el">{row.sub}</small> : null}
      </span>
      {row.aside || row.value !== undefined ? (
        <span className={cx("side", row.tone && TONES[row.tone])}>{row.aside || row.value!.toLocaleString()}</span>
      ) : null}
    </>
  );
  if (!more && link) {
    return (
      <a className="vrow" {...link}>
        {inner}
      </a>
    );
  }
  if (!more) return <div className="vrow">{inner}</div>;
  return (
    <>
      <button
        type="button"
        className="vrow"
        aria-current={current || undefined}
        aria-expanded={onOpen ? undefined : unfolded}
        onClick={onOpen ?? (() => setUnfolded(!unfolded))}
      >
        {inner}
      </button>
      {unfolded && !onOpen ? (
        <div className="vmore">
          <RowDetails row={row} sessionId={sessionId} />
        </div>
      ) : null}
    </>
  );
}

/** All there is about one row, with what can be done with it. */
function RowDetails({ row, sessionId }: { row: ShapeRow; sessionId?: string }) {
  const link = linkTo(row.href);
  return (
    <>
      {row.body ? <Markdown text={row.body} /> : null}
      {link ? (
        <p>
          <a {...link}>
            {link.target ? "打开原网页" : "打开"}
          </a>
        </p>
      ) : null}
      <ShapeButtons buttons={row.actions} sessionId={sessionId} plain />
    </>
  );
}

const DAY = 86_400_000;
const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
const hour = (d: Date) => d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });

function AgendaView({ agenda }: { agenda: ShapeAgenda }) {
  const [now] = useState(() => new Date());
  const dayOf = (at: Date) => {
    const away = Math.round((midnight(at) - midnight(now)) / DAY);
    return away === 0 ? "今天" : away === 1 ? "明天" : at.toLocaleDateString("zh-CN", { month: "long", day: "numeric" });
  };
  return (
    <div className="vagenda">
      {agenda.items.length ? null : <p className="none">没有安排</p>}
      {agenda.items.map((item, i) => {
        const start = new Date(item.start);
        const end = item.end ? new Date(item.end) : null;
        const day = dayOf(start);
        const before = i ? dayOf(new Date(agenda.items[i - 1]!.start)) : "今天";
        const heading = day !== before ? day : null;
        const link = linkTo(item.href);
        return [
          heading ? (
            <p key={`${i}?`} className="hint">
              {heading}
            </p>
          ) : null,
          <div key={i} className={start <= now && (!end || end > now) && day === "今天" ? "now" : undefined}>
            <span className="mono">{hour(start)}</span>
            <span className="x">
              {link ? (
                <a {...link}>
                  {item.text}
                </a>
              ) : (
                item.text
              )}
              <small>{[end ? `到 ${hour(end)}` : "", item.sub].filter(Boolean).join("，")}</small>
            </span>
          </div>,
        ];
      })}
    </div>
  );
}

function FileNodes({ nodes }: { nodes: readonly ShapeFileNode[] }) {
  return (
    <ul className="tree">
      {nodes.map((n) => (
        <li key={n.path}>
          <span className={n.mark ? { new: "add", deleted: "del", modified: "wait" }[n.mark as "new"] : undefined}>
            <Icon name={n.is_dir ? "folder" : "doc"} />
            {n.name}
          </span>
          {n.children?.length ? <FileNodes nodes={n.children} /> : null}
        </li>
      ))}
    </ul>
  );
}

/** What an action is about to run with, to look over first. */
function FormView({ form, sessionId }: { form: ShapeForm; sessionId?: string }) {
  const { actions, start } = useStartAction();
  const action = actions?.find((a) => a.id === form.action);
  const fields = (action?.input ?? []) as unknown as Field[];
  const [changed, setChanged] = useState<Record<string, unknown>>({});
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const running = useRunningActions();
  if (!action) return null;
  const values = { ...initialValues(fields, form.values as Record<string, unknown> | undefined), ...changed };
  if (done) {
    return (
      <p className="work vtext">
        <Icon name="tick" />
        {action.title}：好了
      </p>
    );
  }
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        void start({ action: form.action, input: values }, sessionId).then((run) => {
          setBusy(false);
          if (run) setDone(true);
        });
      }}
    >
      {fields.map((f) => (
        <FieldRow key={f.key} field={f} live value={values[f.key]} onChange={(v) => setChanged((all) => ({ ...all, [f.key]: v }))} />
      ))}
      <div className="acts">
        <Button kind="pri" submit busy={busy || running(form.action, values)} disabled={!!missingFields(fields, values).length}>
          {action.title}
        </Button>
      </div>
    </form>
  );
}
