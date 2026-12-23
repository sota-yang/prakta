import type { ReactNode } from "react";
import { Icon } from "../icons";

/** One settings-like line: what it is, its state or value, its control. */
export function Row({
  mark,
  label,
  about,
  off,
  onOpen,
  children,
}: {
  mark?: ReactNode;
  label: ReactNode;
  about?: ReactNode;
  /** Shown dimmed: it is turned off. */
  off?: boolean;
  /** The line itself opens something. */
  onOpen?: () => void;
  children?: ReactNode;
}) {
  const inner = (
    <>
      {mark}
      <span className="x">
        {label}
        {about ? <small>{about}</small> : null}
      </span>
      {children ? <span className="ctl">{children}</span> : null}
    </>
  );
  const cls = `rowline${off ? " off" : ""}`;
  return onOpen ? (
    <button type="button" className={`${cls} opensrow`} onClick={onOpen}>
      {inner}
      <Icon name="chev" />
    </button>
  ) : (
    <div className={cls}>{inner}</div>
  );
}

/** A short state word; the colour only repeats what it says. */
export function State({ text, ok, bad }: { text: string; ok?: boolean; bad?: boolean }) {
  return <span className={bad ? "errt" : ok ? "okt" : "v"}>{text}</span>;
}

/** A heading that folds what only some people need. */
export function Fold({
  title,
  about,
  open,
  onToggle,
  children,
}: {
  title: string;
  about?: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  return (
    <>
      <button type="button" className={`sectfold${open ? " open" : ""}`} aria-expanded={open} onClick={onToggle}>
        {title}
        {about && !open ? <span className="dim">{about}</span> : null}
        <Icon name="chev" />
      </button>
      {open ? children : null}
    </>
  );
}
