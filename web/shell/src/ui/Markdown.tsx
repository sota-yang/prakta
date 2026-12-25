import { Markdown as NoetaMarkdown } from "@sota-yang/noeta-ui";
import { SlotRegistry, SlotsContext } from "@sota-yang/noeta-web-sdk";
import { memo, useEffect, useState, type ReactNode } from "react";

type Contribution = ReturnType<SlotRegistry["contributions"]>[number];

/** A fenced block with a copy button above its top-right corner. */
function CodeBlock({ code, children }: { code?: string; language?: string; children?: ReactNode }) {
  const [copied, setCopied] = useState<"done" | "failed" | null>(null);
  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(null), 1500);
    return () => window.clearTimeout(t);
  }, [copied]);
  return (
    <div className="mdcode">
      {children}
      <button
        type="button"
        className="mdcopy"
        aria-label="复制代码"
        onClick={() => {
          // No clipboard outside a secure context (plain http on another host).
          if (!navigator.clipboard) return setCopied("failed");
          navigator.clipboard.writeText(code ?? "").then(
            () => setCopied("done"),
            () => setCopied("failed"),
          );
        }}
      >
        {copied === "done" ? "已复制" : copied === "failed" ? "复制失败，请手动选择" : "复制"}
      </button>
    </div>
  );
}

const COPY: Contribution = {
  id: 1,
  plugin: "prakta",
  slot: "codeblock:*",
  order: 0,
  mount: "wrap",
  Component: CodeBlock as Contribution["Component"],
};

/** noeta-ui renders every fenced block with a language as the
 * `codeblock:<language>` slot; this registry wraps each one in `CodeBlock`. */
class CodeBlocks extends SlotRegistry {
  override contributions(slot: string): Contribution[] {
    return slot.startsWith("codeblock:") ? [COPY] : [];
  }
}

const codeBlocks = new CodeBlocks();

const FENCE = /^( {0,3})(`{3,}|~{3,})(.*)$/;

/** Fences without a language named `text`: only a named block reaches the
 * codeblock slot (and so gets its copy button). */
export function nameBareFences(text: string): string {
  if (!text.includes("```") && !text.includes("~~~")) return text;
  let open: string | null = null;
  return text
    .split("\n")
    .map((line) => {
      const m = FENCE.exec(line);
      if (!m) return line;
      const [, indent, fence, info] = m as unknown as [string, string, string, string];
      if (open === null) {
        open = fence;
        return info.trim() ? line : `${indent}${fence}text`;
      }
      if (fence[0] === open[0] && fence.length >= open.length && !info.trim()) open = null;
      return line;
    })
    .join("\n");
}

// `![name](address)` or `![name][reference]`.
const PICTURE = String.raw`!\[([^\]\n]*)\](?:\((?!data:image/|blob:)([^)\s]+)[^)\n]*\)|\[([^\]\n]*)\])`;
const LINKED_PICTURE = new RegExp(String.raw`\[${PICTURE}\](?=[([])`, "g");
const ALONE = new RegExp(PICTURE, "g");
const named = (alt: string, url?: string, ref?: string) => `图片：${alt || url || ref}`;
/** References to pictures that are in the text itself, which are shown. */
const EMBEDDED = /^ {0,3}\[([^\]\n]+)\]:\s*<?(?:data:image\/|blob:)/gim;

function namePictures(text: string, embedded: ReadonlySet<string>): string {
  const shown = (alt: string, ref?: string) => ref !== undefined && embedded.has((ref || alt).toLowerCase());
  return text
    .replace(LINKED_PICTURE, (all: string, alt: string, url?: string, ref?: string) => (shown(alt, ref) ? all : `[${named(alt, url, ref)}]`))
    .replace(ALONE, (all: string, alt: string, url?: string, ref?: string) => {
      if (shown(alt, ref)) return all;
      const name = named(alt, url, ref);
      if (!url) return `[${name}][${ref || alt}]`;
      return /^https?:/i.test(url) ? `[${name}](${url})` : name;
    });
}

/** Pictures from elsewhere are never loaded; noeta-ui names what stands for one in English. */
function linkPictures(text: string): string {
  if (!text.includes("![")) return text;
  const embedded = new Set([...text.matchAll(EMBEDDED)].map((m) => m[1]!.toLowerCase()));
  return text
    .split(/(^ {0,3}```[\s\S]*?^ {0,3}```|^ {0,3}~~~[\s\S]*?^ {0,3}~~~|`[^`\n]+`)/m)
    .map((part, i) => (i % 2 ? part : namePictures(part, embedded)))
    .join("");
}

/**
 * GitHub-flavored markdown as the model writes it (noeta-ui's renderer:
 * tables, quotes, nested lists, links in a new tab, highlighted code); raw
 * HTML is never rendered. `streaming`: text still being written.
 */
export const Markdown = memo(function Markdown({ text, streaming }: { text: string; streaming?: boolean }) {
  return (
    <div className="mdx">
      <SlotsContext.Provider value={codeBlocks}>
        <NoetaMarkdown text={linkPictures(nameBareFences(text))} streaming={streaming} />
      </SlotsContext.Provider>
    </div>
  );
});
