import type { ReactNode } from "react";
import { cx } from "./controls";

/** A titled part of a page; what stands right of the title acts on the whole part. */
export function Section({ title, about, right, children }: { title: ReactNode; about?: ReactNode; right?: ReactNode; children?: ReactNode }) {
  return (
    <>
      <div className="sect">
        <h2>{title}</h2>
        {about ? <span className="hint">{about}</span> : null}
        <span className="sp" />
        {right}
      </div>
      {children}
    </>
  );
}

export function Card({ children, empty, className }: { children?: ReactNode; empty?: ReactNode; className?: string }) {
  const blank = children == null || children === false || (Array.isArray(children) && !children.flat().some(Boolean));
  return <div className={cx("card", className)}>{blank && empty != null ? <p className="none pad">{empty}</p> : children}</div>;
}

/** One line of a card: what it is, a quiet second line, and its control on the right. */
export function Row({ title, about, icon, children, className }: { title: ReactNode; about?: ReactNode; icon?: ReactNode; children?: ReactNode; className?: string }) {
  return (
    <div className={cx("row", className)}>
      {icon}
      <span className="x">
        <span>{title}</span>
        {about ? <small>{about}</small> : null}
      </span>
      {children}
    </div>
  );
}

export function Hero({ title, about, icon, children, big }: { title: ReactNode; about?: ReactNode; icon?: ReactNode; children?: ReactNode; big?: boolean }) {
  return (
    <div className={cx("hero", big && "big")}>
      {icon}
      <div className="x">
        <h1>{title}</h1>
        {about ? big ? <p className="lead">{about}</p> : <span className="hint">{about}</span> : null}
      </div>
      {children}
    </div>
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
  children,
  className,
}: {
  tabs: ReadonlyArray<{ id: T; label: string; count?: number }>;
  value: T;
  onChange: (id: T) => void;
  label: string;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("tabs", className)} role="group" aria-label={label}>
      {tabs.map((t) => (
        <button key={t.id} type="button" aria-pressed={t.id === value} onClick={() => onChange(t.id)}>
          {t.label}
          {t.count ? <span className="n">{t.count}</span> : null}
        </button>
      ))}
      {children}
    </div>
  );
}
