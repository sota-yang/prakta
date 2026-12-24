import { useState, type ReactNode } from "react";
import { useShell } from "../frame/shell";
import { CodeEditor } from "./CodeEditor";
import { Button } from "./controls";
import { Markdown } from "./Markdown";

export const isMarkdown = (name: string) => /\.(md|markdown|mdx)$/i.test(name);

/** A text file read as a page, and corrected as the text it is. */
export function EditableDoc({
  text,
  shown = text,
  name,
  empty,
  label = "编辑",
  children,
  acts,
  onEdit,
  onSave,
}: {
  text: string;
  /** What of it is read, where that is not all. */
  shown?: string;
  /** Its file name, for the colours; code is read as code. */
  name: string;
  empty?: string;
  label?: string;
  /** Under the text while it is read. */
  children?: ReactNode;
  acts?: ReactNode;
  /** Editing starts from `text` as it is now. */
  onEdit?: () => void;
  /** False when it was not saved after all, and editing goes on. */
  onSave?: (text: string) => Promise<unknown>;
}) {
  const shell = useShell();
  const [typed, setTyped] = useState<string | null>(null);
  const [from, setFrom] = useState(text);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (typed === null || typed === from || !onSave) return setTyped(null);
    setBusy(true);
    try {
      if ((await onSave(typed)) !== false) setTyped(null);
    } catch (error) {
      shell.failed(error, "保存失败，请重试");
    } finally {
      setBusy(false);
    }
  };
  if (typed !== null) {
    return (
      <>
        <div className="editor">
          <CodeEditor value={typed} path={name} onChange={setTyped} />
        </div>
        <div className="pdock acts">
          <Button kind="pri" busy={busy} onClick={() => void save()}>
            保存
          </Button>
          <Button kind="quiet" onClick={() => setTyped(null)}>
            取消
          </Button>
        </div>
      </>
    );
  }
  return (
    <>
      <div className="pb">
        {!shown.trim() ? (
          <p className="none">{empty ?? "暂无内容"}</p>
        ) : isMarkdown(name) ? (
          <div className="doc">
            <Markdown text={shown} />
          </div>
        ) : (
          <CodeEditor value={shown} path={name} ariaLabel={name} readOnly />
        )}
        {children}
      </div>
      {onSave || acts ? (
        <div className="pdock acts">
          {onSave ? (
            <Button
              icon="edit"
              onClick={() => {
                onEdit?.();
                setFrom(text);
                setTyped(text);
              }}
            >
              {label}
            </Button>
          ) : null}
          {acts}
        </div>
      ) : null}
    </>
  );
}
