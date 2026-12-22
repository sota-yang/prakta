import { lazy, Suspense, useState, type ReactNode } from "react";
import { ApiError } from "../api/client";
import { clearFileDraft, readFileBase, readFileDraft, writeFileDraft } from "../app/fileDrafts";
import { useShell } from "../app/shellContext";
import { Icon } from "../icons";
import { Button, Segmented } from "./controls";
import { FrontMatter, Markdown } from "./Markdown";

// CodeMirror is a large bundle only file tabs need.
const CodeEditor = lazy(() => import("./CodeEditor").then((m) => ({ default: m.CodeEditor })));

export function isMarkdownPath(path: string): boolean {
  return /\.(md|markdown)$/i.test(path);
}

/** A short fingerprint of a file's text, to notice it changed under a draft. */
export function fingerprint(text: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193);
  return `${text.length}:${(h >>> 0).toString(16)}`;
}

/** A markdown file's leading `---` block and the rest. */
function splitFrontMatter(text: string): { front: string | null; body: string } {
  const m = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/.exec(text);
  return m ? { front: m[1]!, body: text.slice(m[0].length) } : { front: null, body: text };
}

/** 源码 / 预览 switch shown on markdown files. */
export function PreviewToggle({ preview, onChange }: { preview: boolean; onChange: (preview: boolean) => void }) {
  return (
    <Segmented
      value={preview ? "preview" : "source"}
      onChange={(v) => onChange(v === "preview")}
      options={[
        { value: "source", label: "源码" },
        { value: "preview", label: "预览" },
      ]}
    />
  );
}

/** One file's text: the CodeMirror editor, or the rendered markdown preview. */
export function EditorBody({
  value,
  path,
  language,
  readOnly,
  preview,
  onChange,
  onSave,
}: {
  value: string;
  path: string;
  language?: string | null;
  readOnly?: boolean;
  preview?: boolean;
  onChange?: (value: string) => void;
  onSave?: () => void;
}) {
  if (preview) {
    const { front, body } = splitFrontMatter(value);
    return (
      <div className="editor-preview md">
        {front ? <FrontMatter text={front} /> : null}
        <Markdown text={body} />
      </div>
    );
  }
  return (
    <div className="editor-card">
      <Suspense fallback={<div className="empty">正在加载编辑器…</div>}>
        <CodeEditor
          value={value}
          language={language}
          path={path}
          readOnly={readOnly}
          ariaLabel={readOnly ? path : `编辑 ${path}`}
          onChange={onChange}
          onSave={onSave}
        />
      </Suspense>
    </div>
  );
}

/**
 * A centre file tab that saves the whole file (Bot files, skill files):
 * editable at once unless read-only, Ctrl/Cmd+S or 保存, 放弃更改, and a
 * 源码 / 预览 switch on markdown. The unsaved text and the text it started
 * from survive switching tabs (the shell's draft store, under `draftKey`);
 * when the file changes underneath, saving waits for an explicit choice.
 */
export function FileEditor({
  draftKey,
  tabKey,
  path,
  crumb,
  content,
  language,
  readOnly,
  lead,
  actions,
  notice,
  validate,
  onSave,
}: {
  draftKey: string;
  /** The centre tab to mark dirty (its close asks first); none for a tab that shows other things too. */
  tabKey?: string;
  path: string;
  /** Header text; defaults to `path`. */
  crumb?: ReactNode;
  content: string;
  language?: string | null;
  readOnly?: boolean;
  lead?: ReactNode;
  actions?: ReactNode;
  /** Shown between the header and the text (e.g. a reviewer change card). */
  notice?: ReactNode;
  /** A message when the text must not be saved, else null. */
  validate?: (text: string) => string | null;
  onSave: (text: string) => Promise<unknown>;
}) {
  const shell = useShell();
  const store = shell.drafts;
  const [draft, setDraft] = useState<string | null>(() => (readOnly ? null : readFileDraft(store, draftKey)));
  const [preview, setPreview] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const value = draft ?? content;
  const dirty = draft !== null && draft !== content;
  const base = readFileBase(store, draftKey);
  const changedUnder = dirty && !!base && base !== fingerprint(content);

  const markTab = (on: boolean) => {
    if (tabKey) shell.setTabDirty(tabKey, on);
  };
  const discard = () => {
    clearFileDraft(store, draftKey);
    setDraft(null);
    setError(null);
    markTab(false);
  };
  const change = (text: string) => {
    if (text === content) return discard();
    setDraft(text);
    writeFileDraft(store, draftKey, text, base ?? fingerprint(content));
    markTab(true);
  };
  const save = async (overwrite = false) => {
    if (saving || draft === null || !dirty) return;
    if (changedUnder && !overwrite) return;
    const problem = validate?.(draft);
    if (problem) {
      setError(problem);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onSave(draft);
      clearFileDraft(store, draftKey);
      setDraft(null);
      markTab(false);
      shell.toast("已保存");
    } catch (e) {
      setError(e instanceof ApiError ? `保存失败：${e.message}` : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="docv file-doc">
      <div className="dh">
        {lead}
        <span className="mono file-crumb">{crumb ?? path}</span>
        {dirty ? <span className="file-dirty" title="有未保存的更改" /> : null}
        <span className="sp" />
        {readOnly ? <span className="d">只读</span> : null}
        {actions}
        {isMarkdownPath(path) ? <PreviewToggle preview={preview} onChange={setPreview} /> : null}
        {dirty ? (
          <>
            <Button variant="quiet" onClick={discard} disabled={saving}>
              放弃更改
            </Button>
            <Button variant="pri" onClick={() => void save()} disabled={saving || changedUnder}>
              {saving ? "保存中…" : "保存"}
            </Button>
          </>
        ) : null}
      </div>
      {changedUnder ? (
        <div className="docerr conflict" role="alert">
          <Icon name="close" />
          <span>这个文件在你编辑期间被修改过。</span>
          <Button variant="quiet" onClick={discard}>
            重新载入
          </Button>
          <Button variant="pri" onClick={() => void save(true)} disabled={saving}>
            仍要覆盖
          </Button>
        </div>
      ) : null}
      {notice}
      {error ? (
        <div className="docerr" role="alert">
          <Icon name="close" />
          {error}
        </div>
      ) : null}
      <EditorBody
        value={value}
        path={path}
        language={language}
        readOnly={readOnly}
        preview={preview}
        onChange={readOnly ? undefined : change}
        onSave={() => void save()}
      />
    </div>
  );
}
