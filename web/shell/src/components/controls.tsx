import {
  forwardRef,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import { Icon, type IconName } from "../icons";

/** Button variants matching `.btn` / `.btn.pri` / `.btn.quiet` / `.btn.sm`. */
export const Button = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: "default" | "pri" | "quiet";
    size?: "sm";
    icon?: IconName;
    hint?: string;
  }
>(function Button({ variant = "default", size, icon, hint, className, children, ...rest }, ref) {
  const cls = [
    "btn",
    variant === "pri" ? "pri" : "",
    variant === "quiet" ? "quiet" : "",
    size === "sm" ? "sm" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <button ref={ref} className={cls} {...rest}>
      {icon ? <Icon name={icon} /> : null}
      {children}
      {hint ? <span className="k">{hint}</span> : null}
    </button>
  );
});

/** 28x28 icon button (`.ib`). */
export function IconButton({
  icon,
  label,
  active,
  size = "base",
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  icon: IconName;
  label?: string;
  active?: boolean;
  size?: "base" | "sec" | "hov";
}) {
  const cls = ["ib", active ? "on" : "", className ?? ""].filter(Boolean).join(" ");
  const style = size === "sec" ? { width: 22, height: 22 } : size === "hov" ? { width: 22, height: 22 } : undefined;
  return (
    <button type="button" className={cls} style={style} title={label} aria-label={label} {...rest}>
      <Icon name={icon} />
    </button>
  );
}

/** Ghost link button (`.gbtn`). */
export function GhostButton({
  icon,
  children,
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { icon?: IconName }) {
  return (
    <button type="button" className={`gbtn${className ? ` ${className}` : ""}`} {...rest}>
      {icon ? <Icon name={icon} /> : null}
      {children}
    </button>
  );
}


/** Segmented control (`.seg` / `.seg.wide`). */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  wide,
}: {
  label?: string;
  options: Array<{ value: T; label: ReactNode }>;
  value: T;
  onChange: (value: T) => void;
  wide?: boolean;
}) {
  return (
    <div className={`seg${wide ? " wide" : ""}`} role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          className={o.value === value ? "on" : ""}
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Toggle switch (`.tog`). */
export function Toggle({
  on,
  onChange,
  label,
  disabled,
}: {
  on: boolean;
  onChange?: (next: boolean) => void;
  label?: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      className={`tog${on ? " on" : ""}`}
      disabled={disabled}
      onClick={() => onChange?.(!on)}
    />
  );
}

/** Dropdown chevron used inside `.pick` (CVD, stroke-width 2, 11px). */
export function ChevronDown({ className = "cvd" }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="m6 9 6 6 6-6" />
    </svg>
  );
}

/** Picker button (`.pick` / `.pick.sel` / `.pick.mono`). */
// (Button is exported directly above; no re-export alias needed.)
export const Picker = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & { selected?: boolean; mono?: boolean }
>(function Picker({ selected, mono, className, children, ...rest }, ref) {
  const cls = ["pick", selected ? "sel" : "", mono ? "mono" : "", className ?? ""]
    .filter(Boolean)
    .join(" ");
  return (
    <button ref={ref} type="button" className={cls} {...rest}>
      {children}
      <ChevronDown />
    </button>
  );
});
