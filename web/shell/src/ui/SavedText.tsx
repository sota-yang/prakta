import { useState, type InputHTMLAttributes, type TextareaHTMLAttributes } from "react";

/** Saves a text; false when it could not be saved, and what was typed then stays. */
export type SaveText = (value: string) => Promise<boolean>;

/**
 * What is typed, handed over when the box is left. What is saved elsewhere
 * replaces it, unless it is being typed over or could not be saved.
 */
function useTyped(value: string, onSave: SaveText, required?: boolean) {
  // `saved` is what the typing is compared with: `value` can hold a text whose
  // saving failed, or keep less of it than was typed.
  const [now, setNow] = useState({ text: value, saved: value, unsaved: false });
  const [seen, setSeen] = useState(value);
  if (value !== seen && !now.unsaved) {
    setSeen(value);
    setNow({ text: value, saved: value, unsaved: false });
  }
  const commit = async () => {
    const { text, saved, unsaved } = now;
    if (!unsaved) return;
    if (text === saved || (required && !text.trim())) return setNow({ text: value, saved: value, unsaved: false });
    if (await onSave(text)) setNow((later) => ({ text: later.text, saved: text, unsaved: later.text !== text }));
  };
  return { text: now.text, type: (text: string) => setNow((was) => ({ ...was, text, unsaved: true })), commit };
}

interface Saved {
  value: string;
  onSave: SaveText;
  label: string;
}

export function SavedInput({
  value,
  onSave,
  label,
  required,
  ...rest
}: Saved & {
  /** Left empty, it goes back to what it was. */
  required?: boolean;
} & Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "required">) {
  const { text, type, commit } = useTyped(value, onSave, required);
  return (
    <input
      value={text}
      aria-label={label}
      onChange={(e) => type(e.target.value)}
      onBlur={() => void commit()}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !e.nativeEvent.isComposing) e.currentTarget.blur();
      }}
      {...rest}
    />
  );
}

export function SavedTextArea({ value, onSave, label, ...rest }: Saved & Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "value">) {
  const { text, type, commit } = useTyped(value, onSave);
  return <textarea value={text} aria-label={label} onChange={(e) => type(e.target.value)} onBlur={() => void commit()} {...rest} />;
}
