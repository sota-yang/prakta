import { useState, type InputHTMLAttributes, type TextareaHTMLAttributes } from "react";

/** Saves a text; false when it could not be saved, and what was typed then stays. */
export type SaveText = (value: string) => Promise<boolean>;

/**
 * What is typed, handed over when the box is left. What is saved elsewhere
 * replaces it, unless it is being typed over or could not be saved.
 */
function useTyped(value: string, onSave: SaveText, required?: boolean) {
  const [now, setNow] = useState({ text: value, unsaved: false });
  const [seen, setSeen] = useState(value);
  if (value !== seen) {
    setSeen(value);
    if (!now.unsaved) setNow({ text: value, unsaved: false });
  }
  const commit = async () => {
    const { text } = now;
    if (text === value || (required && !text.trim())) return setNow({ text: value, unsaved: false });
    if (await onSave(text)) setNow((later) => (later.text === text ? { text, unsaved: false } : later));
  };
  return { text: now.text, type: (text: string) => setNow({ text, unsaved: true }), commit };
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
