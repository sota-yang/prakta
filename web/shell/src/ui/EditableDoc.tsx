import { useState, type ReactNode } from "react";
import { useShell } from "../frame/shell";
import { CodeEditor } from "./CodeEditor";
import { Button } from "./controls";
import { Markdown } from "./Markdown";

/** A text file read as a page, and corrected as the text it is. */
export function EditableDoc({
  text,
  name,
  empty,
  label = "改字",
  children,
  acts,
  onEdit,
  onSave,
}: {
  text: string;
  /** Its file name, for the colours. */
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
      shell.failed(error, "没存上，请重试");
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
            存好
          </Button>
          <Button kind="quiet" onClick={() => setTyped(null)}>
            不改了
          </Button>
        </div>
      </>
    );
  }
  return (
    <>
      <div className="pb">
        {text.trim() ? (
          <div className="doc">
            <Markdown text={text} />
          </div>
        ) : (
          <p className="none">{empty ?? "还没有内容"}</p>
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
