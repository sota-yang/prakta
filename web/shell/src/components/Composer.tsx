import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  type ReactNode,
  type TextareaHTMLAttributes,
} from "react";
import { Icon } from "../icons";

export interface ComposerHandle {
  focus: () => void;
  setValue: (v: string) => void;
}

/**
 * The composer box (`.comp > .box`): auto-growing textarea capped at 180px,
 * send disabled until text, Enter sends (Shift+Enter newline, IME-safe).
 * Draft text is owned by the parent via `value/onChange` so updates never
 * remount or lose caret.
 */
export function Composer({
  value,
  onChange,
  onSend,
  placeholder,
  ariaLabel = "发送",
  textareaLabel,
  rows = 1,
  left,
  bar,
  readOnly,
  className,
  autoFocus,
  onKeyDown,
  textareaRef,
}: {
  value: string;
  onChange?: (v: string) => void;
  /**
   * Send the trimmed text. May return a promise (or `false`): a rejection or
   * `false` restores the draft so a failed send never eats the user's text.
   */
  onSend?: (text: string) => void | boolean | Promise<void | boolean>;
  placeholder?: string;
  ariaLabel?: string;
  textareaLabel?: string;
  rows?: number;
  left?: ReactNode;
  /** Right-side bar content before the send button (model picker etc.). */
  bar?: ReactNode;
  readOnly?: boolean;
  className?: string;
  autoFocus?: boolean;
  onKeyDown?: TextareaHTMLAttributes<HTMLTextAreaElement>["onKeyDown"];
  textareaRef?: React.Ref<HTMLTextAreaElement>;
}) {
  const innerRef = useRef<HTMLTextAreaElement | null>(null);
  useImperativeHandle(textareaRef as React.Ref<ComposerHandle>, () => ({
    focus: () => innerRef.current?.focus(),
    setValue: (v: string) => onChange?.(v),
  }));

  const grow = useCallback(() => {
    const t = innerRef.current;
    if (!t) return;
    t.style.height = "auto";
    t.style.height = `${Math.min(t.scrollHeight, 180)}px`;
  }, []);

  useEffect(() => {
    grow();
  }, [value, grow]);

  useEffect(() => {
    if (autoFocus) innerRef.current?.focus();
  }, [autoFocus]);

  const send = () => {
    const text = value.trim();
    if (!text || readOnly) return;
    // Optimistic clear; roll the draft back if the send fails and the user
    // has not typed something new in the meantime.
    const result = onSend?.(text);
    onChange?.("");
    requestAnimationFrame(grow);
    const restore = () => {
      const t = innerRef.current;
      if (t && t.value !== "") return;
      onChange?.(text);
      requestAnimationFrame(grow);
    };
    if (result && typeof (result as Promise<unknown>).then === "function") {
      void Promise.resolve(result).then((ok) => {
        if (ok === false) restore();
      }, restore);
    } else if (result === false) {
      restore();
    }
  };

  return (
    <div className={`comp${className ? ` ${className}` : ""}`}>
      <div className="box">
        <textarea
          ref={innerRef}
          rows={rows}
          value={value}
          readOnly={readOnly}
          placeholder={placeholder}
          aria-label={textareaLabel ?? placeholder ?? "消息输入"}
          onChange={(e) => {
            onChange?.(e.target.value);
            grow();
          }}
          onKeyDown={(e) => {
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing &&
              e.keyCode !== 229
            ) {
              e.preventDefault();
              send();
            }
            onKeyDown?.(e);
          }}
        />
        <div className="bar">
          {left}
          <span className="sp" />
          {bar}
          <button
            type="button"
            className="send"
            aria-label={ariaLabel}
            disabled={!value.trim()}
            onClick={send}
          >
            <Icon name="send" />
          </button>
        </div>
      </div>
    </div>
  );
}

/** Read-only composer variant for an owner terminal session (`.box.ro`). */
export function ReadOnlyComposer({
  children,
  action,
  className,
}: {
  children: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={`comp${className ? ` ${className}` : ""}`}>
      <div className="box ro">
        <Icon name="term" />
        <span>{children}</span>
        <span className="sp" />
        {action}
      </div>
    </div>
  );
}
