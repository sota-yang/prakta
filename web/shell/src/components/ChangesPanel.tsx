import { useEffect, useMemo, useRef, useState } from "react";
import { useBranchDiff, useSendMessage, useSessionEntries, useTree } from "../api/queries";
import type { DiffFile, TreeAgentSession } from "../api/types";
import { useDraft } from "../app/drafts";
import { useWorkerActor } from "../app/lookups";
import { findWorkspaceRow, workspaceDiffKey, workspaceFileKey } from "../app/router";
import { useShell } from "../app/shellContext";
import { Icon } from "../icons";
import { changeNotes } from "./changeNotes";
import { Button, GhostButton, IconButton } from "./controls";
import { DiffLines, numberedLines, sameLine, type DiffLineRef } from "./DiffLines";

/** Comments on a branch's changes, kept until they are sent. */
interface Review {
  comments: Array<DiffLineRef & { comment: string }>;
  /** The line being commented on, and what is typed so far. */
  at: DiffLineRef | null;
  draft: string;
  recipient: string;
}

const EMPTY: Review = { comments: [], at: null, draft: "", recipient: "" };

function parseReview(raw: string): Review {
  try {
    return raw ? { ...EMPTY, ...(JSON.parse(raw) as Partial<Review>) } : EMPTY;
  } catch {
    return EMPTY;
  }
}

/** A comment still being typed goes along with the others rather than vanishing. */
const withDraft = (r: Review): Review["comments"] =>
  r.at && r.draft.trim() ? [...r.comments, { ...r.at, comment: r.draft.trim() }] : r.comments;

function reviewMessage(comments: Review["comments"]): string {
  return [
    "请逐条处理下面的代码评审反馈；修改后跑相关测试，并说明每条如何处理。",
    "",
    ...comments.flatMap((c, i) => [
      `${i + 1}. \`${c.path}:${c.line}\`（${c.side === "new" ? "新" : "旧"}行）`,
      `   > ${c.text.trim().slice(0, 300)}`,
      `   ${c.comment.replaceAll("\n", "\n   ")}`,
    ]),
  ].join("\n");
}

/**
 * What changed on a branch, one foldable row per file with why it changed. A
 * click on a line leaves a comment there; the comments go to a conversation of
 * the branch as one message.
 */
export function ChangesPanel({
  projectId,
  branch,
  sessionId,
  focus,
  only,
}: {
  projectId: string;
  branch: string;
  /** The conversation on screen: the default recipient, and where the reasons come from. */
  sessionId?: string;
  /** The file to open at; a new object opens it again. */
  focus?: { path: string };
  /** Shows this file alone. */
  only?: string;
}) {
  const shell = useShell();
  const { data, isError, refetch } = useBranchDiff(projectId, branch);
  const { data: entries } = useSessionEntries(sessionId);
  const { data: tree } = useTree();
  const send = useSendMessage();
  const worker = useWorkerActor();
  const project = tree?.projects.find((p) => p.project.id === projectId);
  const row = project ? findWorkspaceRow(project.branches, branch) : undefined;
  const sessions = useMemo(
    () => (row?.sessions?.length ? row.sessions : row?.session ? [row.session] : []).filter((s) => !s.own_terminal),
    [row],
  );
  const reasons = useMemo(() => changeNotes(entries ?? []), [entries]);

  // The diff is not live; the branch's count in the tree is, so it says when to read again.
  const count = `${row?.changes?.added ?? ""}${row?.changes?.removed ?? ""}`;
  const seen = useRef(count);
  useEffect(() => {
    if (seen.current === count) return;
    seen.current = count;
    void refetch();
  }, [count, refetch]);

  const files = (data?.files ?? []).filter((f) => !only || f.path === only);
  const [open, setOpen] = useState<Set<string> | null>(null);
  const opened = open ?? new Set(only ? [only] : focus ? [focus.path] : files.slice(0, 1).map((f) => f.path));
  const [shownFocus, setShownFocus] = useState(focus);
  if (shownFocus !== focus) {
    setShownFocus(focus);
    if (focus) setOpen(new Set([...opened, focus.path]));
  }
  const list = useRef<HTMLDivElement>(null);
  const ready = !!data;
  useEffect(() => {
    if (!focus || !ready) return;
    const el = [...(list.current?.querySelectorAll<HTMLElement>("[data-path]") ?? [])].find((x) => x.dataset.path === focus.path);
    el?.scrollIntoView?.({ block: "start" });
  }, [focus, ready]);
  const toggle = (path: string) => {
    const next = new Set(opened);
    if (next.has(path)) next.delete(path);
    else next.add(path);
    setOpen(next);
  };

  const [raw, setRaw] = useDraft(shell.drafts, `review:${projectId}:${branch}`);
  const review = useMemo(() => parseReview(raw), [raw]);
  const update = (next: Partial<Review>) => setRaw(JSON.stringify({ ...review, ...next }));
  const [failed, setFailed] = useState(false);
  // The default is picked once a comment exists. After that only the owner
  // changes it: a recipient that leaves the list blocks sending instead of
  // silently sending the review to another conversation.
  const recipient =
    review.recipient ||
    ((sessions.find((s) => s.id === sessionId) ??
      sessions.find((s) => s.status === "running" || s.status === "waiting") ??
      sessions[0])?.id ??
      "");
  const missing = !!recipient && !sessions.some((s) => s.id === recipient);
  const outgoing = withDraft(review);
  const nameOf = (s: TreeAgentSession | undefined) => (s ? (worker(s.worker)?.name ?? s.title) : "");

  const pick = (at: DiffLineRef) => {
    if (review.at && sameLine(review.at, at)) return;
    setFailed(false);
    update({ comments: outgoing, at, draft: "", recipient });
  };
  const sendReview = async () => {
    if (!recipient || missing || !outgoing.length || send.isPending) return;
    setFailed(false);
    try {
      await send.mutateAsync({ sessionId: recipient, text: reviewMessage(outgoing) });
      setRaw("");
      shell.toast(`已发给 ${nameOf(sessions.find((s) => s.id === recipient))}`);
    } catch {
      setFailed(true);
    }
  };

  if (isError) {
    return (
      <div className="empty">
        这里的改动读不到。
        <br />
        <GhostButton onClick={() => void refetch()}>重试</GhostButton>
      </div>
    );
  }
  if (!data) return null;
  if (!files.length) {
    return <div className="empty">{only ? "这个文件现在没有改动" : shell.pro && data.base ? `和 ${data.base} 比，还没有改动` : "还没有改动"}</div>;
  }

  const under = (at: DiffLineRef) => (
    <>
      {review.comments.map((c, i) =>
        sameLine(c, at) ? (
          <Comment key={i} text={c.comment} onRemove={() => update({ comments: review.comments.filter((_, n) => n !== i) })} />
        ) : null,
      )}
      {review.at && sameLine(review.at, at) ? (
        <CommentForm
          at={review.at}
          value={review.draft}
          onChange={(draft) => update({ draft })}
          onCancel={() => update({ at: null, draft: "" })}
          onAdd={() => update({ comments: outgoing, at: null, draft: "" })}
        />
      ) : null}
    </>
  );
  // A comment whose line is gone since still goes out, so it still shows.
  const lost = review.comments.filter((c) => {
    const file = data.files?.find((f) => f.path === c.path);
    return !file || !numberedLines(file).some((l) => l.ref && sameLine(l.ref, c));
  });

  return (
    <div className="changes">
      <div className="changelist" ref={list}>
        <div className="changesum">
          <span>{only ? "改了这个文件" : `改了 ${files.length} 个文件`}</span>
          <span className="mono">
            <span className="add">+{sum(files, "added")}</span> <span className="del">−{sum(files, "removed")}</span>
          </span>
          {shell.pro && data.base ? <span className="dim el">和 {data.base} 比</span> : null}
          <span className="sp" />
          {only ? (
            <GhostButton onClick={() => shell.go(workspaceDiffKey(projectId, branch))}>看全部改动</GhostButton>
          ) : files.length > 1 ? (
            <GhostButton onClick={() => setOpen(opened.size < files.length ? new Set(files.map((f) => f.path)) : new Set())}>
              {opened.size < files.length ? "全部展开" : "全部收起"}
            </GhostButton>
          ) : null}
        </div>
        {files.map((f) => {
          const on = opened.has(f.path);
          const why = reasons.get(f.path);
          return (
            <section key={f.path} className={`changefile${on ? " open" : ""}`} data-path={f.path}>
              <div className="changehead">
                <button type="button" aria-expanded={on} onClick={() => toggle(f.path)}>
                  <Icon name="chev" className="cv" />
                  <span className="x">
                    {why ? <span className="why">{why}</span> : null}
                    <span className={`mono path${why ? " sub" : ""}`}>{f.path}</span>
                  </span>
                  <span className="mono">
                    {f.added || !f.removed ? <span className="add">+{f.added ?? 0}</span> : null}
                    {f.removed ? <span className="del"> −{f.removed}</span> : null}
                  </span>
                </button>
                {f.status !== "deleted" ? (
                  <IconButton
                    icon="upright"
                    label="打开这个文件"
                    onClick={() => shell.go(workspaceFileKey(projectId, branch, f.path), undefined, { preview: true })}
                  />
                ) : null}
              </div>
              {on ? <DiffLines file={f} onLine={sessions.length ? pick : undefined} under={under} /> : null}
            </section>
          );
        })}
      </div>
      {sessions.length && (outgoing.length || missing) ? (
        <section className="changefoot" aria-label="要发出去的意见">
          {lost.length ? (
            <div className="lostcomments">
              <p>下面这几条对应的行已经变了，仍会一起发出去：</p>
              {lost.map((c) => (
                <Comment
                  key={`${c.path}:${c.line}:${c.comment}`}
                  where={`${c.path}:${c.line}`}
                  text={c.comment}
                  onRemove={() => update({ comments: review.comments.filter((x) => x !== c) })}
                />
              ))}
            </div>
          ) : null}
          {missing ? (
            <p className="errt" role="alert">
              原来选的对话已经不在了，请重新选择发给谁。
            </p>
          ) : null}
          {failed ? (
            <p className="errt" role="alert">
              发送失败，意见都还在，请重试。
            </p>
          ) : null}
          <div className="changesend">
            <span>发给</span>
            {sessions.length > 1 || missing ? (
              <select aria-label="发给哪个对话" value={missing ? "" : recipient} onChange={(e) => update({ recipient: e.target.value })}>
                {missing ? (
                  <option value="" disabled>
                    请重新选择
                  </option>
                ) : null}
                {sessions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </select>
            ) : (
              <strong className="el">{nameOf(sessions[0])}</strong>
            )}
            <span className="sp" />
            <Button
              size="sm"
              variant="pri"
              disabled={!recipient || missing || !outgoing.length || send.isPending}
              onClick={() => void sendReview()}
            >
              {send.isPending ? "发送中…" : `发送 ${outgoing.length} 条意见`}
            </Button>
          </div>
        </section>
      ) : null}
    </div>
  );
}

const sum = (files: DiffFile[], side: "added" | "removed") => files.reduce((n, f) => n + (f[side] ?? 0), 0);

function Comment({ text, where, onRemove }: { text: string; where?: string; onRemove: () => void }) {
  return (
    <div className="linecomment">
      {where ? <span className="mono dim">{where}</span> : null}
      <p>{text}</p>
      <IconButton icon="close" size="sec" label="删除这条意见" onClick={onRemove} />
    </div>
  );
}

function CommentForm({
  at,
  value,
  onChange,
  onCancel,
  onAdd,
}: {
  at: DiffLineRef;
  value: string;
  onChange: (value: string) => void;
  onCancel: () => void;
  onAdd: () => void;
}) {
  return (
    <form
      className="linecomment writing"
      onSubmit={(e) => {
        e.preventDefault();
        if (value.trim()) onAdd();
      }}
    >
      <textarea
        autoFocus
        rows={2}
        value={value}
        placeholder="这里想怎么改？"
        aria-label={`对 ${at.path} ${at.side === "new" ? "新" : "旧"}第 ${at.line} 行的意见`}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && value.trim()) onAdd();
        }}
      />
      <div>
        <Button size="sm" variant="quiet" type="button" onClick={onCancel}>
          取消
        </Button>
        <Button size="sm" variant="pri" type="submit" disabled={!value.trim()}>
          添加
        </Button>
      </div>
    </form>
  );
}
