import { useEffect, useRef, type ReactNode } from "react";

/**
 * A native modal: focus stays inside, Escape and a click beside it close it
 * unless `busy`. `step` names what it shows; each new one gets the focus.
 */
export function ModalDialog({
  label,
  step,
  busy,
  className,
  onClose,
  children,
}: {
  label: string;
  step?: string;
  busy?: boolean;
  className?: string;
  onClose: () => void;
  children: ReactNode;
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

  useEffect(() => {
    ref.current?.querySelector<HTMLElement>("input, textarea, select, .btn.pri")?.focus();
  }, [step]);

  const close = () => {
    if (!busy) onClose();
  };
  return (
    <dialog
      ref={ref}
      className={`modal${className ? ` ${className}` : ""}`}
      aria-label={label}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        e.preventDefault();
        // The frame closes its drawer on the same key.
        e.stopPropagation();
        close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      {children}
    </dialog>
  );
}
