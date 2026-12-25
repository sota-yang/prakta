import { useState, type ReactNode } from "react";
import type { Ask } from "../api/types";
import { go, path } from "../frame/route";
import { Pictures } from "../conversation/Pictures";
import { picturesIn, usePictures, withPictures } from "../conversation/usePictures";
import { Markdown } from "../ui/Markdown";
import { Button } from "../ui/controls";
import { AskFields } from "./AskFields";
import type { Answer } from "./useAnswer";

/** What a question says after its first line. */
function restOf(question: string): string {
  const lines = question.split("\n");
  return lines.slice(lines.findIndex((l) => l.trim()) + 1).join("\n").trim();
}

/** Everything of a question under its first line: the reasons, a reply to look over, and the answers. */
export function AskBody({
  ask,
  onAnswer,
  busy,
  say = "field",
  children,
}: {
  ask: Ask;
  onAnswer: (answer: Answer, draft?: string) => void;
  busy: boolean;
  /** Own words are typed here, or in the box under it. */
  say?: "field" | "below";
  /** More buttons after the answers. */
  children?: ReactNode;
}) {
  const [draft, setDraft] = useState(ask.draft ?? "");
  const [own, setOwn] = useState("");
  const sent = usePictures(`ask:${ask.id}`, ask.session_id);
  const rest = restOf(ask.question);
  const about = ask.options.filter((o) => o.description);
  const send = (answer: Answer) => onAnswer(answer, ask.draft == null ? undefined : draft.trim());
  return (
    <>
      {rest ? <Markdown text={rest} /> : null}
      {ask.quote ? (
        <blockquote className="quoted">
          <small>{ask.quote.from}</small>
          {ask.quote.text}
        </blockquote>
      ) : null}
      {ask.facts?.length ? (
        <dl className="goal">
          {ask.facts.map((f) => [<dt key={`${f.label}?`}>{f.label}</dt>, <dd key={f.label}>{f.text}</dd>])}
        </dl>
      ) : null}
      {about.length ? (
        <dl className="goal">
          {about.map((o) => [<dt key={`${o.label}?`}>{o.label}</dt>, <dd key={o.label}>{o.description}</dd>])}
        </dl>
      ) : null}
      {ask.draft != null ? (
        <textarea className="in reply" rows={3} aria-label="回复内容" value={draft} onChange={(e) => setDraft(e.target.value)} />
      ) : null}
      {ask.fields ? <AskFields asked={ask.fields} busy={busy} onDone={(text) => send({ text })} /> : null}
      {say === "field" && ask.allow_text ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const text = withPictures(own.trim(), sent.pictures);
            if (text && !sent.coming.length) send({ text });
          }}
        >
          <Pictures
            pictures={sent.pictures}
            coming={sent.coming}
            onRemove={(p) => sent.change((now) => now.filter((q) => q.url !== p.url))}
            onCancel={sent.cancel}
          />
          <input
            className="in full"
            value={own}
            placeholder="输入回复"
            aria-label="输入回复"
            autoComplete="off"
            onChange={(e) => setOwn(e.target.value)}
            onPaste={(e) => {
              const pasted = picturesIn(e.clipboardData);
              if (!pasted.length) return;
              e.preventDefault();
              void sent.add(pasted);
            }}
          />
        </form>
      ) : null}
      <div className="acts">
        {ask.options.map((o, i) => (
          <Button key={i} kind={i ? "plain" : "pri"} disabled={busy} onClick={() => send({ option: i })}>
            {o.label}
          </Button>
        ))}
        {(ask.extra_actions ?? []).map((a) => {
          const session = (a.open_pane as { session_id?: string } | null | undefined)?.session_id;
          return session ? (
            <Button key={a.label} kind="quiet" onClick={() => go(path("c", session))}>
              {a.label}
            </Button>
          ) : null;
        })}
        {children}
      </div>
    </>
  );
}
