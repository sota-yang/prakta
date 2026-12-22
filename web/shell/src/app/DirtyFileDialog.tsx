import { useEffect, useRef } from "react";
import { Button } from "../components/controls";
import { Icon } from "../icons";

export function DirtyFileDialog({
  path,
  saving,
  error,
  onCancel,
  onDiscard,
  onSave,
}: {
  path: string;
  saving: boolean;
  error: string | null;
  onCancel: () => void;
  onDiscard: () => void;
  onSave: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    return () => {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    };
  }, []);

  return (
    <dialog
      ref={ref}
      className="dirty-dialog"
      aria-labelledby="dirty-dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!saving) onCancel();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget && !saving) onCancel();
      }}
    >
      <div className="dirty-dialog-icon">
        <Icon name="doc" />
      </div>
      <h2 id="dirty-dialog-title">保存修改？</h2>
      <p className="dirty-dialog-path mono" title={path}>
        {path}
      </p>
      <p className="dirty-dialog-note">关闭标签会丢弃尚未保存的修改。</p>
      {error ? <p className="errt" role="alert">{error}</p> : null}
      <div className="dirty-dialog-actions">
        <Button variant="quiet" onClick={onCancel} disabled={saving}>
          取消
        </Button>
        <Button variant="quiet" onClick={onDiscard} disabled={saving}>
          不保存
        </Button>
        <Button variant="pri" onClick={onSave} disabled={saving}>
          {saving ? "保存中…" : "保存并关闭"}
        </Button>
      </div>
    </dialog>
  );
}
