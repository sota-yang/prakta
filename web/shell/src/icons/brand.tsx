// Marks of services and engines: a solid glyph on the service's own colour, so
// a plugin or a coding agent is recognised before its name is read.
import type { ReactNode } from "react";
import { Icon, ICONS, type IconName } from "./index";

const line = (d: ReactNode, width = 2) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {d}
  </svg>
);
const solid = (d: string, viewBox = "0 0 24 24") => (
  <svg viewBox={viewBox} fill="currentColor" aria-hidden="true">
    <path d={d} />
  </svg>
);

interface Mark {
  color: string;
  glyph: ReactNode;
  /** Hue of the page tint around the mark. */
  hue: number;
  /** Drawn on white, because the glyph itself carries the colours. */
  light?: boolean;
}

const MARKS: Record<string, Mark> = {
  tg: {
    color: "#2AABEE",
    hue: 232,
    glyph: solid(
      "M21.4 3.6 2.9 10.8c-.9.4-.9 1.2 0 1.5l4.6 1.5 1.8 5.6c.2.7.9.8 1.4.3l2.6-2.5 4.8 3.5c.7.4 1.3.2 1.5-.7l3-14.9c.2-1-.4-1.8-1.2-1.5zM8.4 13.4l9.3-6-7.3 7.2-.3 3.3z",
    ),
  },
  fs: {
    color: "#3370FF",
    hue: 262,
    glyph: line(<path d="M4.5 19.5c7.5-.4 13.2-5.6 15-15-6.4 1.5-11.6 5-13.6 10.2M4.5 19.5 6 14.7M9 15.5c2-1 4-2.8 5.5-5" />),
  },
  gh: {
    color: "#1F2328",
    hue: 262,
    glyph: solid(
      "M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.4 7.4 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z",
      "0 0 16 16",
    ),
  },
  cc: {
    color: "#D97757",
    hue: 40,
    glyph: line(<path d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6 5.6 18.4" />, 2.2),
  },
  codex: { color: "#0D0D0F", hue: 262, glyph: line(<path d="m5.5 7 5 5-5 5M13 17.5h6" />, 2.4) },
  noeta: {
    color: "#2C3A5E",
    hue: 262,
    glyph: line(
      <>
        <circle cx="6.5" cy="7" r="2.2" />
        <circle cx="17.5" cy="7" r="2.2" />
        <circle cx="12" cy="17.5" r="2.2" />
        <path d="M8.7 7h6.6M7.6 9l3.3 6.6M16.4 9l-3.3 6.6" />
      </>,
    ),
  },
  slack: {
    color: "#fff",
    hue: 330,
    light: true,
    glyph: (
      <svg viewBox="2 2 20 20" aria-hidden="true">
        <g strokeWidth="4" strokeLinecap="round" fill="none">
          <path d="M9.2 4.5v5.2" stroke="#36C5F0" />
          <path d="M4.5 14.6h5" stroke="#E01E5A" />
          <path d="M14.8 14.4v5.1" stroke="#ECB22E" />
          <path d="M14.6 9.2h5" stroke="#2EB67D" />
        </g>
      </svg>
    ),
  },
  mail: {
    color: "#EA4B3C",
    hue: 28,
    glyph: line(
      <>
        <rect x="3.5" y="5.5" width="17" height="13" rx="2.2" />
        <path d="m4.5 7.5 7.5 6 7.5-6" />
      </>,
    ),
  },
  gem: {
    color: "#4A7DF5",
    hue: 262,
    glyph: solid("M12 2c.7 5.7 4.3 9.3 10 10-5.7.7-9.3 4.3-10 10-.7-5.7-4.3-9.3-10-10 5.7-.7 9.3-4.3 10-10z"),
  },
  linear: {
    color: "#5E6AD2",
    hue: 280,
    glyph: line(<path d="M4 14.5 9.5 20M3.6 9.6l10.8 10.8M5.6 6.1l12.3 12.3M9.6 3.9l10.5 10.5" />, 2.1),
  },
  cal: {
    color: "#14A06F",
    hue: 160,
    glyph: line(
      <>
        <rect x="4" y="5.5" width="16" height="14.5" rx="2.4" />
        <path d="M4 10.5h16M8.5 3.5v4M15.5 3.5v4" />
      </>,
    ),
  },
  fdoc: { color: "#2B5BD7", hue: 262, glyph: line(<path d="M6.5 3.5h7l4 4v13h-11zM9.5 12h5M9.5 15.8h5" />) },
  web: {
    color: "#0E8C86",
    hue: 190,
    glyph: line(
      <>
        <circle cx="11" cy="11" r="6.5" />
        <path d="m16 16 4 4" />
      </>,
      2.3,
    ),
  },
  news: {
    color: "#E8871E",
    hue: 60,
    glyph: line(<path d="M4 5.5h12.5V19H6a2 2 0 0 1-2-2zM16.5 9.5H20V17a2 2 0 0 1-3.5 1.3M7.5 9.5H13M7.5 13H13" />),
  },
  board: { color: "#4B53BC", hue: 275, glyph: line(<path d="M5.5 19v-6M12 19V5M18.5 19V9" />, 2.8) },
  guard: {
    color: "#8A56C9",
    hue: 300,
    glyph: line(<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4" />, 2.2),
  },
  appr: { color: "#2A8F57", hue: 155, glyph: line(<path d="m5 12.5 4.5 4.5L19 7.5" />, 2.8) },
  mcp: {
    color: "#5B6472",
    hue: 262,
    glyph: line(<path d="M9 3.5v5M15 3.5v5M6.5 8.5h11v3a5.5 5.5 0 0 1-11 0zM12 17v3.5" />),
  },
};
MARKS["tg-own"] = MARKS.tg!;
MARKS["fs-own"] = MARKS.fs!;

/** Stable hue for a name without a mark of its own. */
function hueFor(name: string): number {
  let n = 0;
  for (const ch of name) n = (n * 31 + ch.codePointAt(0)!) % 360;
  return n;
}

export function brandHue(name: string): number {
  return MARKS[name]?.hue ?? hueFor(name);
}

export type BrandSize = "xs" | "sm" | "base" | "l" | "m" | "xl" | "xxl";

/** A service or engine mark; an unknown one gets its icon (or the plug) on a colour of its own. */
export function BrandMark({ name, size = "base" }: { name: string; size?: BrandSize }) {
  const mark = MARKS[name];
  const cls = `brandmark ${size}${mark?.light ? " light" : ""}`;
  if (mark) {
    return (
      <span className={cls} style={{ background: mark.color }} aria-hidden="true">
        {mark.glyph}
      </span>
    );
  }
  return (
    <span className={cls} style={{ background: `oklch(.52 .11 ${hueFor(name)})` }} aria-hidden="true">
      <Icon name={name in ICONS ? (name as IconName) : "plug"} />
    </span>
  );
}
