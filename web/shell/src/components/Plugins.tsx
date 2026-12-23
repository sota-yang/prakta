import type { CSSProperties, ReactNode } from "react";
import type { Plugin } from "../api/types";
import { Icon } from "../icons";
import { BrandMark, brandHue } from "../icons/brand";
import { Button } from "./controls";

/** The tint of a service's own page and card, drawn from its mark's hue. */
export function brandTint(icon: string): CSSProperties {
  return { "--h": String(brandHue(icon)) } as CSSProperties;
}

/** One service in the grid. The whole tile opens its page; the button is the one thing to do about it. */
export function PluginTile({
  icon,
  name,
  about,
  problem,
  action,
  onOpen,
}: {
  icon: string;
  name: string;
  about?: string | null;
  /** Shown instead of `about` while it does not work. */
  problem?: string;
  action?: { label: string; onClick: () => void };
  onOpen: () => void;
}) {
  return (
    <div className="plugintile">
      <BrandMark name={icon} size="m" />
      <span className="x">
        <button type="button" className="opens" onClick={onOpen}>
          {name}
        </button>
        <small className={problem ? "errt" : undefined}>{problem ?? about}</small>
      </span>
      {action ? (
        <Button size="sm" aria-label={`${action.label} ${name}`} onClick={action.onClick}>
          {action.label}
        </Button>
      ) : null}
    </div>
  );
}

/** A wide card for one thing to add, with its own example requests as the picture. */
export function FeaturedPlugin({
  icon,
  name,
  about,
  examples,
  onOpen,
  onConnect,
}: {
  icon: string;
  name: string;
  about?: string | null;
  examples: string[];
  onOpen: () => void;
  onConnect: () => void;
}) {
  return (
    <div className="featured" style={brandTint(icon)}>
      <div className="saying" aria-hidden="true">
        {examples.slice(0, 2).map((x) => (
          <p key={x}>{x}</p>
        ))}
      </div>
      <div className="featuredfoot">
        <BrandMark name={icon} size="m" />
        <span className="x">
          <button type="button" className="opens" onClick={onOpen}>
            {name}
          </button>
          <small>{about}</small>
        </span>
        <Button size="sm" variant="pri" aria-label={`连接 ${name}`} onClick={onConnect}>
          连接
        </Button>
      </div>
    </div>
  );
}

/** What the author says it can do, and what it will not. Statements, not permissions. */
export function Abilities({ abilities = [], limits = [] }: Pick<Plugin, "abilities" | "limits">) {
  return (
    <ul className="abilities">
      {abilities.map((x) => (
        <li key={x}>
          <Icon name="tick" />
          {x}
        </li>
      ))}
      {limits.map((x) => (
        <li key={x} className="limit">
          <Icon name="eye" />
          {x}
        </li>
      ))}
    </ul>
  );
}

/** Requests to try; without `onTry` they only show what will be possible. */
export function Examples({ examples, onTry }: { examples: string[]; onTry?: (text: string) => void }) {
  return (
    <div className="examples">
      {examples.map((x) =>
        onTry ? (
          <button key={x} type="button" onClick={() => onTry(x)}>
            {x}
            <Icon name="chev" />
          </button>
        ) : (
          <p key={x}>{x}</p>
        ),
      )}
    </div>
  );
}

/** What the manifest declares, in its own terms. */
export function Declarations({ rows }: { rows: Array<{ what: string; detail?: string | null }> }) {
  return (
    <dl className="declared">
      {rows.map((r, i) => (
        <div key={`${r.what}-${i}`}>
          <dt>{r.what}</dt>
          <dd>{r.detail}</dd>
        </div>
      ))}
    </dl>
  );
}

export function PluginHeader({
  icon,
  name,
  about,
  problem,
  children,
}: {
  icon: string;
  name: string;
  about?: string | null;
  problem?: ReactNode;
  /** The action on the right. */
  children?: ReactNode;
}) {
  return (
    <header className="pluginhead" style={brandTint(icon)}>
      <BrandMark name={icon} size="xxl" />
      <div className="x">
        <h1>{name}</h1>
        {about ? <p>{about}</p> : null}
        {problem ? <p className="errt">{problem}</p> : null}
      </div>
      {children}
    </header>
  );
}
