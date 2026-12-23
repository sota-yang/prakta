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

const MAX_HEIGHT = 220;

/**
 * The message box: an auto-growing textarea over one bar. Enter sends
 * (Shift+Enter is a newline, IME-safe). Draft text is owned by the parent via
 * `value/onChange` so updates never remount or lose the caret.
 */
export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  placeholder,
  ariaLabel = "发送",
  textareaLabel,
  left,
  bar,
  busy,
  big,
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
  /** Set while there is something to stop: an empty box then stops it. */
  onStop?: () => void;
  placeholder?: string;
  ariaLabel?: string;
  textareaLabel?: string;
  left?: ReactNode;
  /** Right-side bar content before the send button (model picker etc.). */
  bar?: ReactNode;
  /** A send is on its way. */
  busy?: boolean;
  big?: boolean;
  readOnly?: boolean;
  className?: string;
  autoFocus?: boolean;
  onKeyDown?: TextareaHTMLAttributes<HTMLTextAreaElement>["onKeyDown"];
  textareaRef?: React.Ref<ComposerHandle>;
}) {
  const innerRef = useRef<HTMLTextAreaElement | null>(null);
  useImperativeHandle(textareaRef, () => ({
    focus: () => {
      const t = innerRef.current;
      t?.focus();
      t?.setSelectionRange(t.value.length, t.value.length);
    },
    setValue: (v: string) => onChange?.(v),
  }));

  const grow = useCallback(() => {
    const t = innerRef.current;
    if (!t) return;
    t.style.height = "auto";
    t.style.height = `${Math.min(t.scrollHeight, MAX_HEIGHT)}px`;
  }, []);

  useEffect(() => {
    grow();
  }, [value, grow]);

  useEffect(() => {
    if (autoFocus) innerRef.current?.focus({ preventScroll: true });
  }, [autoFocus]);

  const send = () => {
    const text = value.trim();
    if (!text || readOnly || busy) return;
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

  const stops = !!onStop && !value.trim();
  return (
    <div className={`comp${big ? " big" : ""}${className ? ` ${className}` : ""}`}>
      <textarea
        ref={innerRef}
        rows={1}
        value={value}
        readOnly={readOnly}
        placeholder={placeholder}
        aria-label={textareaLabel ?? placeholder ?? "消息输入"}
        onChange={(e) => {
          onChange?.(e.target.value);
          grow();
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
            e.preventDefault();
            send();
          }
          onKeyDown?.(e);
        }}
      />
      <div className="bar">
        <div className="barleft">{left}</div>
        <div className="barright">
          {bar}
          {stops ? (
            <button type="button" className="send" aria-label="停止" title="停止" onClick={onStop}>
              <Icon name="stop" />
            </button>
          ) : (
            <button
              type="button"
              className="send"
              aria-label={ariaLabel}
              title={ariaLabel}
              aria-busy={busy || undefined}
              disabled={!value.trim() || busy}
              onClick={send}
            >
              {busy ? <span className="st run" /> : <Icon name="send" />}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

/** Where the composer would be when nothing can be said here. */
export function ReadOnlyComposer({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="comp readonly">
      <Icon name="eye" />
      <span>{children}</span>
      {action}
    </div>
  );
}
