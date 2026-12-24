import type { ReactNode } from "react";
import { cx, IconButton } from "../ui/controls";
import { ErrorBoundary } from "../ui/ErrorBoundary";
import { ColumnEdge, useColumnStyle } from "./ColumnEdge";
import { useShell } from "./shell";

export interface PaneSpec {
  /** Changes when something else is opened, which then comes in from the right. */
  id: string;
  body: ReactNode;
  /** For reading: a document, a page, slides. */
  wide?: boolean;
  full?: boolean;
}

/**
 * One page: the middle, and beside it the one thing that is looked at. A page
 * without `pane` has no right column and no button for it.
 */
export function Page({
  head,
  actions,
  pane,
  scroll = true,
  children,
}: {
  /** Left in the top bar: who or what this page is about. */
  head?: ReactNode;
  actions?: ReactNode;
  pane?: PaneSpec | null;
  /** False when the page scrolls inside itself. */
  scroll?: boolean;
  children: ReactNode;
}) {
  const shell = useShell();
  const open = !!pane && shell.pane.open;
  const column = pane?.wide ? "wide" : "pane";
  const sized = useColumnStyle(column);
  // Where it covers the page or all of the window there is nothing beside it to give room to.
  const sizable = open && !shell.narrow && !pane.full;
  return (
    <>
      <main id="main" className={cx("enter", !head && !pane && shell.left.open && "bare")}>
        <header className="mh">
          {shell.left.open ? null : <IconButton icon="side" label="展开左栏" onClick={shell.left.toggle} />}
          {head}
          <span className="sp" />
          {actions}
          {pane ? (
            <IconButton icon="panel" label={open ? "关闭右栏" : "打开右栏"} on={open} onClick={() => shell.pane.set(!open)} />
          ) : null}
        </header>
        {scroll ? <div className="scroll">{children}</div> : children}
      </main>
      <aside
        id="panel"
        className={cx(open && "open", pane?.wide && "wide", open && pane?.full && "full")}
        data-sized
        style={sizable ? sized : undefined}
      >
        {sizable ? <ColumnEdge key={column} column={column} /> : null}
        {open ? (
          <div className="pin came" key={pane.id}>
            <ErrorBoundary of={pane.id} instead={<Broken />}>
              {pane.body}
            </ErrorBoundary>
          </div>
        ) : null}
      </aside>
    </>
  );
}

function Broken() {
  return (
    <>
      <PaneHead title="" />
      <div className="pb">
        <p className="none">加载失败</p>
      </div>
    </>
  );
}

/** The bar on top of the right column. */
export function PaneHead({ title, icon, back, children }: { title: ReactNode; icon?: ReactNode; back?: () => void; children?: ReactNode }) {
  const shell = useShell();
  return (
    <header className="ph">
      {back ? <IconButton icon="back" label="返回" onClick={back} /> : null}
      {icon}
      <b className="el" role="heading" aria-level={2}>
        {title}
      </b>
      <span className="sp" />
      {children}
      <IconButton icon="close" label="关闭右栏" onClick={() => shell.pane.set(false)} />
    </header>
  );
}

/** Who a page is about, in its top bar. */
export function PageWho({ mark, name, about }: { mark: ReactNode; name: ReactNode; about?: ReactNode }) {
  return (
    <span className="who1">
      {mark}
      <span className="x">
        <b className="el">{name}</b>
        {about ? <small className="el">{about}</small> : null}
      </span>
    </span>
  );
}
