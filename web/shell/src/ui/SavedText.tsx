import { useState, type InputHTMLAttributes, type TextareaHTMLAttributes } from "react";

/** What is typed, handed over when the box is left; what is saved elsewhere replaces it unless it is being typed over. */
function useTyped(value: string, onSave: (value: string) => void) {
  const [typed, setTyped] = useState(value);
  const [seen, setSeen] = useState(value);
  if (value !== seen) {
    setSeen(value);
    setTyped(value);
  }
  return { typed, setTyped, commit: () => typed !== value && onSave(typed) };
}

interface Saved {
  value: string;
  onSave: (value: string) => void;
  label: string;
}

export function SavedInput({ value, onSave, label, ...rest }: Saved & Omit<InputHTMLAttributes<HTMLInputElement>, "value">) {
  const { typed, setTyped, commit } = useTyped(value, onSave);
  return (
    <input
      value={typed}
      aria-label={label}
      onChange={(e) => setTyped(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !e.nativeEvent.isComposing) e.currentTarget.blur();
      }}
      {...rest}
    />
  );
}

export function SavedTextArea({ value, onSave, label, ...rest }: Saved & Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "value">) {
  const { typed, setTyped, commit } = useTyped(value, onSave);
  return <textarea value={typed} aria-label={label} onChange={(e) => setTyped(e.target.value)} onBlur={commit} {...rest} />;
}
