import { useState } from "react";
import { Markdown } from "./Markdown";

/** Long words are cut until asked for. */
export function LongText({ text, markdown, chars = 480, lines = 9 }: { text: string; markdown?: boolean; chars?: number; lines?: number }) {
  const long = text.length > chars || text.split("\n").length > lines;
  const [whole, setWhole] = useState(false);
  return (
    <>
      <span className={long && !whole ? "clamp" : undefined}>{markdown ? <Markdown text={text} /> : text}</span>
      {long ? (
        <button type="button" className="tx" aria-expanded={whole} onClick={() => setWhole(!whole)}>
          {whole ? "收起" : "展开全部"}
        </button>
      ) : null}
    </>
  );
}
