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
  onSave?: (text: string) => Promise<unknown>;
}) {
  const shell = useShell();
  const [typed, setTyped] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (typed === null || typed === text || !onSave) return setTyped(null);
    setBusy(true);
    try {
      await onSave(typed);
      setTyped(null);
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
            <Button icon="edit" onClick={() => setTyped(text)}>
              {label}
            </Button>
          ) : null}
          {acts}
        </div>
      ) : null}
    </>
  );
}
