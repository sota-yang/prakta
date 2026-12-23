import type { OutputBrief, OutputKind } from "../api/types";
import { Icon, type IconName } from "../icons";

const ICONS: Record<OutputKind, IconName> = { text: "doc", page: "desktop", image: "image", file: "clip", changes: "branch" };
const NAMES: Record<OutputKind, string> = { text: "文档", page: "网页", image: "图片", file: "文件", changes: "代码改动" };

export const outputIcon = (output: Pick<OutputBrief, "kind" | "name">): IconName =>
  output.kind === "file" && /\.(pptx?|key|odp)$/i.test(output.name) ? "slides" : ICONS[output.kind];

/** `文档，第 2 版` */
export function outputAbout(output: Pick<OutputBrief, "kind" | "name" | "version">, changes?: { added: number; removed: number } | null): string {
  const ext = output.kind === "file" ? output.name.split(".").pop()?.toUpperCase() : undefined;
  return [
    changes ? "" : ext && ext.length < 6 && ext !== output.name.toUpperCase() ? `${ext} 文件` : NAMES[output.kind],
    changes ? `+${changes.added} −${changes.removed}` : "",
    output.version > 1 ? `第 ${output.version} 版` : "",
  ]
    .filter(Boolean)
    .join("，");
}

/** Something made, to open beside. */
export function OutputCard({
  output,
  changes,
  current,
  onOpen,
}: {
  output: OutputBrief;
  changes?: { added: number; removed: number } | null;
  current?: boolean;
  onOpen: () => void;
}) {
  return (
    <button type="button" className="out" aria-current={current || undefined} onClick={onOpen}>
      <span className={`oi k-${output.kind}`}>
        <Icon name={outputIcon(output)} />
      </span>
      <span className="x">
        <b className="el">{output.title}</b>
        <small>{outputAbout(output, changes)}</small>
      </span>
      <Icon name="chev" />
    </button>
  );
}
