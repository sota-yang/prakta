import { Icon } from "../icons";
import { Button } from "./controls";

export interface AgentFileNode {
  id: string;
  path: string;
  note?: string;
  depth: number;
  kind: "file" | "dir" | "rest";
  icon?: "doc" | "folder" | "dot";
  onClick?: () => void;
}

/** Agent file tree in the right pane (`.afiles > .ftree`). */
export function AgentFileTree({ nodes, selectedId }: { nodes: AgentFileNode[]; selectedId?: string }) {
  return (
    <div className="afiles">
      <div className="ftree" style={{ border: 0 }}>
        {nodes.map((n) => (
          <div
            key={n.id}
            className={`n${n.kind === "dir" ? " dir" : ""}${n.kind === "rest" ? " rest" : ""}${selectedId === n.id ? " on" : ""}`}
            role={n.kind === "file" ? "button" : undefined}
            tabIndex={n.kind === "file" ? 0 : undefined}
            style={{ paddingLeft: 10 + n.depth * 16 }}
            onClick={n.onClick}
            onKeyDown={(e) => {
              if (n.kind === "file" && e.key === "Enter") n.onClick?.();
            }}
          >
            <Icon name={n.icon ?? (n.kind === "dir" ? "folder" : "doc")} />
            <span className="fn">{n.path.split("/").pop()}</span>
            {n.note ? <em>{n.note}</em> : null}
          </div>
        ))}
      </div>
    </div>
  );
}

/** Reviewer change card (`.ask.chg`). */
export function ChangeCard({
  title,
  line,
  onRevert,
  onTrace,
}: {
  title: string;
  line: string;
  onRevert?: () => void;
  onTrace?: () => void;
}) {
  return (
    <div className="ask chg">
      <div className="q">{title}</div>
      <div className="in2">
        <div className="dline">+ {line}</div>
        <div className="opts">
          {onRevert ? <Button onClick={onRevert}>撤销</Button> : null}
          {onTrace ? (
            <button type="button" className="lnk" onClick={onTrace}>
              查看过程
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
