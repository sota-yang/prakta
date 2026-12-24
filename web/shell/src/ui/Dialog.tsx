import { useEffect, useLayoutEffect, useRef, type MouseEvent, type ReactNode } from "react";
import { cx } from "./controls";

/**
 * A modal box: focus stays in it and goes back to where it was. Escape or a
 * click beside it closes it; with something `filled` in, only Escape does, and
 * one that `stays` is closed by its own buttons alone.
 */
export function Dialog({
  label,
  className,
  filled,
  stays,
  onClose,
  children,
}: {
  label: string;
  className?: string;
  filled?: boolean;
  stays?: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  // A click that began inside, like selecting text, is no click beside it.
  const beganBeside = useRef(false);
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    dialog.querySelector<HTMLElement>("input, textarea, .btn.pri, .btn.danger")?.focus();
    return () => {
      dialog.close?.();
      if (before?.isConnected) before.focus({ preventScroll: true });
    };
  }, []);
  // The button that was pressed is disabled while it works: the keys stay in the box.
  useEffect(() => {
    const dialog = ref.current;
    if (stays && dialog && !dialog.contains(document.activeElement)) dialog.focus();
  }, [stays]);
  const isBeside = (e: MouseEvent<HTMLDialogElement>) => {
    if (e.target !== e.currentTarget) return false;
    const box = e.currentTarget.getBoundingClientRect();
    return e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom;
  };
  return (
    <dialog
      ref={ref}
      className={cx("box", className)}
      aria-label={label}
      tabIndex={-1}
      onClose={(e) => {
        // A browser closes it by itself when Escape is pressed again and again.
        const dialog = e.currentTarget;
        if (dialog.open || !dialog.isConnected) return;
        if (stays) dialog.showModal();
        else onClose();
      }}
      onCancel={(e) => {
        e.preventDefault();
        if (!stays) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape" || e.nativeEvent.isComposing) return;
        e.preventDefault();
        e.stopPropagation();
        if (!stays) onClose();
      }}
      onMouseDown={(e) => {
        // The first click beside an open menu only closes the menu.
        beganBeside.current = isBeside(e) && !e.currentTarget.querySelector('[role="menu"]');
      }}
      onClick={(e) => {
        if (beganBeside.current && isBeside(e) && !filled && !stays) onClose();
      }}
    >
      {children}
    </dialog>
  );
}
