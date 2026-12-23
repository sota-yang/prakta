import type { ButtonHTMLAttributes, ReactNode, Ref } from "react";
import { Icon, type IconName } from "../icons";

export const cx = (...names: Array<string | false | null | undefined>) => names.filter(Boolean).join(" ");

type ButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "type"> & {
  kind?: "plain" | "pri" | "quiet" | "danger";
  size?: "sm" | "md" | "lg";
  icon?: IconName;
  busy?: boolean;
  submit?: boolean;
  /** Pressed, for a button that switches something. */
  on?: boolean;
  ref?: Ref<HTMLButtonElement>;
};

export function Button({ kind = "plain", size = "sm", icon, busy, submit, on, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      type={submit ? "submit" : "button"}
      className={cx("btn", kind !== "plain" && kind, size !== "md" && size, on && "on", className)}
      aria-pressed={on}
      aria-busy={busy || undefined}
      disabled={disabled || busy}
      {...rest}
    >
      {busy ? <span className="spin" /> : icon ? <Icon name={icon} /> : null}
      {children}
    </button>
  );
}

/** A square button that is only an icon; `label` is its name and tooltip. */
export function IconButton({
  icon,
  label,
  small,
  on,
  className,
  ...rest
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "type"> & { icon: IconName; label: string; small?: boolean; on?: boolean }) {
  return (
    <button type="button" className={cx("ib", small && "xs", on && "on", className)} aria-label={label} title={label} {...rest}>
      <Icon name={icon} />
    </button>
  );
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
  disabled,
}: {
  options: ReadonlyArray<readonly [T, string]>;
  value: T | null | undefined;
  onChange: (value: T) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <span className="seg" role="group" aria-label={label}>
      {options.map(([id, text]) => (
        <button key={id} type="button" aria-pressed={id === value} disabled={disabled} onClick={() => onChange(id)}>
          {text}
        </button>
      ))}
    </span>
  );
}

export function Switch({
  on,
  onChange,
  label,
  disabled,
}: {
  on: boolean;
  onChange: (on: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className="sw"
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!on)}
    />
  );
}

/** What is chosen, and a menu to choose another. */
export function Pick({
  label,
  onOpen,
  children,
  className,
  disabled,
}: {
  label: string;
  onOpen: (at: HTMLElement) => void;
  children: ReactNode;
  className?: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className={cx("pick", className)}
      aria-haspopup="menu"
      aria-label={label}
      disabled={disabled}
      onClick={(e) => onOpen(e.currentTarget)}
    >
      {children}
      <Icon name="down" />
    </button>
  );
}

export function SearchBox({ value, onChange, label }: { value: string; onChange: (value: string) => void; label: string }) {
  return (
    <input className="in find" type="search" value={value} placeholder={label} aria-label={label} onChange={(e) => onChange(e.target.value)} />
  );
}
