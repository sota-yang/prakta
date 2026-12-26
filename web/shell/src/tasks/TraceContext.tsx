import { useState } from "react";
import { useTraceContext } from "../api/queries";
import type { CallContext } from "../api/types";
import { fromHere, go } from "../frame/route";
import { Icon } from "../icons";
import { lengthText, tokensText } from "../settings/tokensText";
import { Button } from "../ui/controls";
import { PART_NAMES, partGroups, type PartGroup } from "./traceModel";

type Part = CallContext["parts"][number];

/** What a model call was sent, by what filled it; each part opens to its text. */
export function TraceContext({ sessionId, stepId }: { sessionId: string; stepId: string }) {
  const { data, isError } = useTraceContext(sessionId, stepId);
  if (!data) return isError ? <p className="none">无法还原：没有这次调用的记录，或 Bot 已删除</p> : <span className="spin" />;
  const groups = partGroups(data.parts);
  const most = Math.max(1, ...groups.map((g) => g.tokens));
  const size = data.measured ?? data.estimated;
  return (
    <div className="ctx">
      <p>
        <b>{tokensText(size)}</b> tokens{data.measured == null ? "（估算）" : ""}，
        {data.window_known ? (
          `占模型上下文长度 ${lengthText(data.window)} 的 ${share(size, data.window)}`
        ) : (
          <>
            按默认的上下文长度 {lengthText(data.window)} 计算，已占 {share(size, data.window)}
            <Button kind="quiet" onClick={() => go(fromHere("set/model"))}>
              设置长度
            </Button>
          </>
        )}
      </p>
      {groups.map((group) => (
        <Group key={group.kind} group={group} most={most} />
      ))}
      <small>各部分的大小是估算值。消息是当时发送的内容；系统提示词和工具定义取自 Bot 当前的设置，可能与当时不同。</small>
    </div>
  );
}

const share = (size: number, window: number) => `${Math.round((size / Math.max(1, window)) * 100)}%`;

function Group({ group, most }: { group: PartGroup; most: number }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="trr use" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="chev" />
        <span className="x el">
          {PART_NAMES[group.kind]}
          {group.parts.length > 1 ? <span className="mut"> {group.parts.length}</span> : null}
        </span>
        <span className="meter" aria-hidden="true">
          <i style={{ width: `${(group.tokens / most) * 100}%` }} />
        </span>
        <span className="v num">{tokensText(group.tokens)}</span>
      </button>
      {open ? (
        <div className="tru">
          {group.parts.map((part, i) => (
            <PartRow key={i} part={part} only={group.parts.length === 1} />
          ))}
        </div>
      ) : null}
    </>
  );
}

function PartRow({ part, only }: { part: Part; only: boolean }) {
  const [open, setOpen] = useState(only);
  const text = (
    <pre>
      {part.text}
      {part.cut ? "\n…（仅显示开头）" : ""}
    </pre>
  );
  if (only) return <div className="stepd">{text}</div>;
  const title = part.name || firstLine(part.text) || "（无文字）";
  return (
    <div className="stepd">
      <button type="button" className="trr" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="chev" />
        <span className={part.name ? "x el mono" : "x el"}>{part.kind === "instructions" && !part.name ? "系统提示词" : title}</span>
        <span className="v num">{tokensText(part.tokens)}</span>
      </button>
      {open ? text : null}
    </div>
  );
}

const firstLine = (text: string) => text.split("\n").find((line) => line.trim())?.trim().slice(0, 200) ?? "";
