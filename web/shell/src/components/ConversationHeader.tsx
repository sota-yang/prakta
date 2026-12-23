import type { ReactNode } from "react";
import type { ActorRef, ChangeStat } from "../api/types";
import { useShell } from "../app/shellContext";
import { PaneButton } from "./AppFrame";
import { Aic } from "./Avatar";
import { Button, IconButton } from "./controls";
import { hasChanges } from "./MergeNotice";
import { ChangeCount } from "./ResultCard";

/**
 * The line above a conversation: what it is about, who does it and where,
 * then what can be done with it. The frame shows the panel's button itself
 * where it has tabs or a top bar.
 */
export function ConversationHeader({
  title,
  about,
  children,
  onMore,
  pane = true,
}: {
  /** Left out where the frame around it already says it. */
  title?: ReactNode;
  about?: ReactNode;
  children?: ReactNode;
  onMore?: (anchor: HTMLElement) => void;
  pane?: boolean;
}) {
  const shell = useShell();
  return (
    <header className="convtop">
      <div className="convid">
        {title}
        {about ? <div className="convabout">{about}</div> : null}
      </div>
      <span className="sp" />
      {children}
      {onMore ? <IconButton icon="more" label="更多操作" aria-haspopup="menu" onClick={(e) => onMore(e.currentTarget)} /> : null}
      {pane && !shell.pro && !shell.mobile && shell.pane.available ? (
        <PaneButton open={shell.pane.open} onToggle={shell.pane.toggle} />
      ) : null}
    </header>
  );
}

/** Who does the work here; opens their page. */
export function ActorButton({ actor, onClick }: { actor: ActorRef; onClick?: () => void }) {
  return (
    <button type="button" className="actorbtn" title={`查看${actor.name}`} onClick={onClick}>
      <Aic actor={actor} size="xs" />
      <span className="el">{actor.name}</span>
    </button>
  );
}

/** Opens what changed on the branch; nothing while it has no changes. */
export function ChangesButton({
  changes,
  uncounted = false,
  onClick,
}: {
  changes?: ChangeStat | null;
  /** The branch has changes the count does not cover yet. */
  uncounted?: boolean;
  onClick: () => void;
}) {
  if (!uncounted && !hasChanges(changes)) return null;
  return (
    <Button size="sm" className="no-m" onClick={onClick}>
      改动 <ChangeCount changes={changes} />
    </Button>
  );
}
