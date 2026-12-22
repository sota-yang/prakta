import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../api/client";
import {
  useBranchDiff,
  useBranchFile,
  useSaveBranchFileContent,
  useSendMessage,
  useTree,
} from "../api/queries";
import { Button } from "../components/controls";
import { EditorBody, isMarkdownPath, PreviewToggle } from "../components/FileEditor";
import { DiffView, type DiffReviewTarget } from "../components/panes";
import { Icon } from "../icons";
import { useShell } from "../app/shellContext";
import { findWorkspaceRow, workspaceDiffKey } from "../app/router";
import {
  clearFileDraft,
  fileBaseKey,
  readFileBase,
  readFileDraft,
  writeFileDraft,
} from "../app/fileDrafts";

/** Branch-scoped diff centre tab (`wd:<project>/<branch>[/<path>]`). */
export function WdDiffView({
  projectId,
  branch,
  path,
}: {
  projectId: string;
  branch: string;
  path?: string;
}) {
  const shell = useShell();
  const { data } = useBranchDiff(projectId, branch);
  const files = path ? (data?.files ?? []).filter((f) => f.path === path) : (data?.files ?? []);
  const one = path ? files[0] : undefined;
  const tree = useTree();
  const send = useSendMessage();
  const project = tree.data?.projects.find((p) => p.project.id === projectId);
  const branchRow = project ? findWorkspaceRow(project.branches, branch) : undefined;
  const sessions = useMemo(
    () =>
      branchRow?.sessions?.length
        ? branchRow.sessions
        : branchRow?.session
          ? [branchRow.session]
          : [],
    [branchRow],
  );
  const paramSid = shell.params.get("session");
  const [recipient, setRecipient] = useState("");
  const [draftTarget, setDraftTarget] = useState<DiffReviewTarget | null>(null);
  const [draft, setDraft] = useState("");
  const [comments, setComments] = useState<Array<DiffReviewTarget & { comment: string }>>([]);
  const [reviewError, setReviewError] = useState<string | null>(null);
  // The default is picked once. After that only the owner changes it: a
  // recipient that leaves the list blocks sending instead of silently
  // retargeting the review at another run.
  if (!recipient && sessions.length) {
    setRecipient(
      (paramSid && sessions.some((s) => s.id === paramSid) ? paramSid : null) ??
        sessions.find((s) => s.status === "running" || s.status === "waiting")?.id ??
        sessions[0]!.id,
    );
  }
  const recipientMissing = !!recipient && !sessions.some((s) => s.id === recipient);

  const chooseLine = (target: DiffReviewTarget) => {
    if (draftTarget && draft.trim()) {
      setComments((all) => [...all, { ...draftTarget, comment: draft.trim() }]);
    }
    setDraftTarget(target);
    setDraft("");
    setReviewError(null);
  };

  const addComment = () => {
    if (!draftTarget || !draft.trim()) return;
    setComments((all) => [...all, { ...draftTarget, comment: draft.trim() }]);
    setDraftTarget(null);
    setDraft("");
  };

  // A comment still being typed goes out with the rest rather than vanishing.
  const outgoing = draftTarget && draft.trim() ? [...comments, { ...draftTarget, comment: draft.trim() }] : comments;

  const sendReview = async () => {
    if (!recipient || recipientMissing || !outgoing.length || send.isPending) return;
    const body = [
      "请逐条处理下面的代码评审反馈；修改后跑相关测试，并说明每条如何处理。",
      "",
      ...outgoing.flatMap((c, i) => [
        `${i + 1}. \`${c.path}:${c.line}\`（${c.side === "new" ? "新" : "旧"}行）`,
        `   > ${c.text.trim().slice(0, 300)}`,
        `   ${c.comment.replaceAll("\n", "\n   ")}`,
      ]),
    ].join("\n");
    try {
      await send.mutateAsync({ sessionId: recipient, text: body });
      setComments([]);
      setDraftTarget(null);
      setDraft("");
      setReviewError(null);
      shell.toast(`评审反馈已发给 ${sessions.find((s) => s.id === recipient)?.title ?? recipient}`);
    } catch {
      setReviewError("发送失败，批注已保留，请重试");
    }
  };
  return (
    <div className="body" data-sk={`wd:${projectId}:${branch}${path ? `:${path}` : ""}`}>
      <div className="docv">
        <div className="dh">
          <span className="mono">
            {projectId} / {path ?? `${branch} 的改动`}
          </span>
          <span className="sp" />
          {path ? (
            <>
              {one ? (
                <span className="mono">
                  <span className="add">+{one.added ?? 0}</span>{" "}
                  <span className="del">−{one.removed ?? 0}</span>
                </span>
              ) : null}
              <Button variant="quiet" onClick={() => shell.go(workspaceDiffKey(projectId, branch))}>
                全部改动
              </Button>
            </>
          ) : data ? (
            <span className="mono">
              <span className="add">+{data.added ?? 0}</span>{" "}
              <span className="del">−{data.removed ?? 0}</span>
            </span>
          ) : null}
        </div>
        {data && !files.length ? (
          <div className="empty">
            {path ? "此文件暂无改动" : `相对 ${data.base ?? "base"} 暂无改动`}
          </div>
        ) : data ? (
          <DiffView files={files} onReviewLine={sessions.length ? chooseLine : undefined} />
        ) : null}
        {sessions.length && (draftTarget || comments.length) ? (
          <section className="review-composer" aria-label="代码评审反馈">
            <div className="review-recipient">
              <span>发给</span>
              {sessions.length > 1 || recipientMissing ? (
                <select
                  aria-label="发送到对话"
                  value={recipientMissing ? "" : recipient}
                  onChange={(e) => setRecipient(e.target.value)}
                >
                  {recipientMissing ? (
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
                <strong>{sessions[0]?.title ?? recipient}</strong>
              )}
            </div>
            {recipientMissing ? (
              <p className="errt" role="alert">
                原来选的对话已不在这个工作区的列表里，请重新选择发给谁。
              </p>
            ) : null}
            {comments.map((c, i) => (
              <div className="review-comment" key={`${c.path}:${c.line}:${i}`}>
                <span className="mono">
                  {c.path}:{c.line}
                </span>
                <p>{c.comment}</p>
                <button type="button" onClick={() => setComments((all) => all.filter((_, n) => n !== i))}>
                  移除
                </button>
              </div>
            ))}
            {draftTarget ? (
              <div className="review-draft">
                <div className="review-target mono">
                  {draftTarget.path}:{draftTarget.line}（{draftTarget.side === "new" ? "新" : "旧"}行）
                </div>
                <textarea
                  autoFocus
                  aria-label={`对 ${draftTarget.path} ${draftTarget.side === "new" ? "新" : "旧"}第 ${draftTarget.line} 行的批注`}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  placeholder="输入批注…"
                  rows={3}
                />
                <div className="review-actions">
                  <Button
                    variant="quiet"
                    onClick={() => {
                      setDraftTarget(null);
                      setDraft("");
                    }}
                  >
                    取消
                  </Button>
                  <Button variant="pri" onClick={addComment} disabled={!draft.trim()}>
                    加入反馈
                  </Button>
                </div>
              </div>
            ) : null}
            {reviewError ? <p className="errt" role="alert">{reviewError}</p> : null}
            {outgoing.length ? (
              <div className="review-send">
                <span>{outgoing.length} 条批注会合并成一条消息。</span>
                <Button
                  variant="pri"
                  onClick={() => void sendReview()}
                  disabled={!recipient || recipientMissing || send.isPending}
                >
                  {send.isPending ? "发送中…" : `发送 ${outgoing.length} 条反馈`}
                </Button>
              </div>
            ) : null}
          </section>
        ) : null}
      </div>
    </div>
  );
}

/**
 * One file of a branch worktree as a workspace-scoped centre tab
 * (`wf:<project>/<branch>/<path>`). CodeMirror edits directly; saves carry
 * the sha256 fingerprint and a stale fingerprint gets a reload/overwrite banner.
 */
export function WfFileView({
  projectId,
  branch,
  path,
}: {
  projectId: string;
  branch: string;
  path: string;
}) {
  const shell = useShell();
  const { data, isError, refetch } = useBranchFile(projectId, branch, path);
  const save = useSaveBranchFileContent();
  const tabKey = `wf:${projectId}:${branch}:${path}`;
  const store = shell.drafts;

  // Buffer + the sha it descends from live in the DraftStore so switching
  // centre tabs (which unmounts this view) does not lose edits.
  const [draft, setDraft] = useState<string | null>(() => readFileDraft(store, tabKey));
  const [error, setError] = useState<string | null>(null);
  const [saveConflict, setSaveConflict] = useState(false);
  const [preview, setPreview] = useState(false);
  const draftRef = useRef(draft);
  useEffect(() => {
    draftRef.current = draft;
  }, [draft]);
  const savingRef = useRef(false);

  const content = data?.content ?? "";
  const value = draft ?? content;
  const dirty = draft !== null && draft !== content;

  // While clean, the stored base sha follows the server. A background focus
  // refetch under a dirty buffer must not advance it; instead derive an
  // external-change conflict during render so the CAS guard stays intact.
  useEffect(() => {
    if (!data?.sha256 || draftRef.current !== null) return;
    store.set(fileBaseKey(tabKey), data.sha256);
  }, [data?.sha256, store, tabKey]);

  const baseSha = readFileBase(store, tabKey);
  const externalChanged =
    draft !== null && !!baseSha && !!data?.sha256 && data.sha256 !== baseSha;
  const conflict = saveConflict || externalChanged;

  const markDirty = (v: string) => {
    setDraft(v);
    writeFileDraft(store, tabKey, v, readFileBase(store, tabKey) ?? data?.sha256 ?? null);
    shell.setTabDirty(tabKey, v !== content);
  };
  const clearDirty = () => shell.setTabDirty(tabKey, false);
  const resetBuffer = () => {
    clearFileDraft(store, tabKey);
    setDraft(null);
    setSaveConflict(false);
    clearDirty();
  };

  const doSave = async (force = false) => {
    if (savingRef.current || draft === null) return;
    savingRef.current = true;
    setError(null);
    setSaveConflict(false);
    const baseSha = readFileBase(store, tabKey) ?? data?.sha256 ?? null;
    try {
      await save.mutateAsync({
        project: projectId,
        branch,
        path,
        content: draft,
        baseSha,
        force,
      });
      resetBuffer();
      shell.toast("已保存");
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setSaveConflict(true);
      } else {
        setError(e instanceof ApiError ? e.message : "保存失败，请重试");
      }
    } finally {
      savingRef.current = false;
    }
  };

  return (
    <div className="body" data-sk={`wf:${projectId}:${branch}:${path}`}>
      <div className="docv file-doc">
        <div className="dh">
          <span className="mono file-crumb">
            {projectId} / {path}
          </span>
          <button
            type="button"
            className="crumb-copy"
            title="复制相对路径"
            onClick={() => {
              void navigator.clipboard?.writeText(path).then(
                () => shell.toast("路径已复制"),
                () => shell.toast("复制失败"),
              );
            }}
          >
            复制路径
          </button>
          {dirty ? <span className="file-dirty" title="有未保存的更改" /> : null}
          <span className="sp" />
          {isMarkdownPath(path) ? <PreviewToggle preview={preview} onChange={setPreview} /> : null}
          {dirty ? (
            <>
              <Button variant="quiet" onClick={resetBuffer} disabled={save.isPending}>
                放弃更改
              </Button>
              <Button variant="pri" onClick={() => void doSave(false)} disabled={save.isPending}>
                {save.isPending ? "保存中…" : "保存"}
              </Button>
            </>
          ) : null}
        </div>
        {conflict ? (
          <div className="docerr conflict" role="alert">
            <Icon name="close" />
            <span>这个文件在你打开后被另一个 Agent 或进程改过。</span>
            <Button
              variant="quiet"
              onClick={() => {
                resetBuffer();
                void refetch();
              }}
            >
              重新载入
            </Button>
            <Button variant="pri" onClick={() => void doSave(true)} disabled={save.isPending}>
              仍要覆盖
            </Button>
          </div>
        ) : null}
        {error ? (
          <div className="docerr" role="alert">
            <Icon name="close" />
            {error}
          </div>
        ) : null}
        {isError ? (
          <div className="empty">无法读取该文件</div>
        ) : data ? (
          <EditorBody
            value={value}
            language={data.language}
            path={path}
            preview={preview}
            onChange={markDirty}
            onSave={() => void doSave(false)}
          />
        ) : null}
      </div>
    </div>
  );
}
