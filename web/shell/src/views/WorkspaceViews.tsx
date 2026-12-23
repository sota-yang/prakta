import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { useBranchFile, useSaveBranchFileContent } from "../api/queries";
import { ChangesPanel } from "../components/ChangesPanel";
import { Button } from "../components/controls";
import { EditorBody, isMarkdownPath, PreviewToggle } from "../components/FileEditor";
import { Icon } from "../icons";
import { useShell } from "../app/shellContext";
import {
  clearFileDraft,
  fileBaseKey,
  readFileBase,
  readFileDraft,
  writeFileDraft,
} from "../app/fileDrafts";

/** A branch's changes as a view of its own (`wd:<project>/<branch>[/<path>]`). */
export function WdDiffView({ projectId, branch, path }: { projectId: string; branch: string; path?: string }) {
  const shell = useShell();
  return (
    <div className="body changesview" data-sk={`wd:${projectId}:${branch}${path ? `:${path}` : ""}`}>
      <ChangesPanel projectId={projectId} branch={branch} only={path} sessionId={shell.params.get("session") ?? undefined} />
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
            <span>这个文件在你打开后被别的助手或程序改过。</span>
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
