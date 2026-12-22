import { type CSSProperties, type ReactNode } from "react";
import { Icon, type IconName } from "../icons";
import { IconButton } from "./controls";
import { StateGlyph } from "./StateGlyph";

/** Row wrapper matching `.row` with the prototype's modifier classes. */
export function TreeRow({
  active,
  open,
  sub,
  wt,
  more,
  unread,
  onClick,
  onMenu,
  children,
  className,
  style,
  ariaExpanded,
  role = "button",
  onKeyDown,
  onContextMenu,
}: {
  active?: boolean;
  open?: boolean;
  sub?: boolean;
  wt?: boolean;
  more?: boolean;
  /** Bold with a dot: something moved since the owner last looked. */
  unread?: boolean;
  onClick?: () => void;
  /** Right-click and the hover ⋯ open the row's menu at `el`. */
  onMenu?: (el: HTMLElement) => void;
  children: ReactNode;
  className?: string;
  style?: CSSProperties;
  ariaExpanded?: boolean;
  role?: "button" | "row";
  onKeyDown?: React.KeyboardEventHandler<HTMLButtonElement>;
  onContextMenu?: React.MouseEventHandler<HTMLButtonElement>;
}) {
  const cls = [
    "row",
    active ? "on" : "",
    open ? "open" : "",
    sub ? "sub" : "",
    wt ? "wt" : "",
    more ? "more" : "",
    unread ? "unread" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");
  const description = unread ? "未读" : undefined;
  if (!onMenu) {
    return (
      <button
        type="button"
        className={cls}
        role={role}
        style={style}
        aria-expanded={ariaExpanded}
        aria-description={description}
        onClick={onClick}
        onKeyDown={onKeyDown}
        onContextMenu={onContextMenu}
      >
        {children}
      </button>
    );
  }
  // The ⋯ button cannot sit inside the row's own button, so the row becomes
  // a container of the two (the project row's shape).
  return (
    <div
      className={cls}
      style={style}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClick?.();
      }}
      onContextMenu={(e) => {
        e.preventDefault();
        onMenu(e.currentTarget);
      }}
    >
      <button
        type="button"
        className="row-main"
        role={role}
        aria-expanded={ariaExpanded}
        aria-description={description}
        onClick={onClick}
        onKeyDown={onKeyDown}
      >
        {children}
      </button>
      <IconButton icon="more" size="hov" className="hov" label="更多操作" onClick={(e) => onMenu(e.currentTarget)} />
    </div>
  );
}

/** Twist chevron slot (`.tw`); empty for rows without children. */
export function Twisty({ has, onClick }: { has?: boolean; onClick?: (e: React.MouseEvent) => void }) {
  if (!has) return <span className="tw" />;
  return (
    <span
      className="tw"
      aria-hidden="true"
      onClick={(e) => {
        e.stopPropagation();
        onClick?.(e);
      }}
    >
      <Icon name="chev" />
    </span>
  );
}

export function TreeSection({ label, action }: { label: string; action?: ReactNode }) {
  return (
    <div className="sec">
      {label}
      {action}
    </div>
  );
}

/** Channel/context icon inside a sub-row (`.ci`). */
export function RowIcon({ name }: { name: IconName }) {
  return (
    <span className="ci">
      <Icon name={name} />
    </span>
  );
}

export function BranchLine({ branch, now }: { branch: string; now: ReactNode }) {
  return (
    <span className="two">
      <span className="br">{branch}</span>
      <span className="now">{now}</span>
    </span>
  );
}

export function DiffStat({ add, del }: { add?: string; del?: string }) {
  if (!add && !del) return null;
  return (
    <>
      {add ? <span className="add">{add}</span> : null}
      {del ? <span className="del">{del}</span> : null}
    </>
  );
}

export function StateSlot({ state }: { state?: Parameters<typeof StateGlyph>[0]["state"] }) {
  return <StateGlyph state={state ?? "idle"} />;
}
