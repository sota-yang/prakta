---
status: active
created: 2026-12-22
owner: claude
branch: ui-overhaul-tabs-plugins
---

# Tab strip overflow, plugin pages and UI detail fixes

## Goal

Make the centre tab strip usable with many tabs, rework the plugin detail and
market pages around what the real backend returns, and fix the layout bugs
found in a full-screen pass at 1440 / 1000 / 390 px.

## Non-goals

- No server or API contract changes (plugin sections stay as the server sends them).
- No restyle of overview, session, trace or workspace pages beyond the listed fixes.
- No new navigation model: mobile keeps the single top bar with its select.

## Context

- The tab strip (`.tabs`) uses `flex: 0 1 auto` with `min-width: 44px` and no
  overflow policy: with 21 tabs at 1440 px titles collapse to 0 px; at 1000 px
  the strip overflows and `+` moves off-screen; no tab list; no persistence.
- `PluginsView` discards the server's only real section (`清单声明`) and restricts
  the detail page to 640 px, leaving the right half empty.
- Mock settings fields use `label` while the form reads `title`, exposing raw
  keys (`morning_brief`).

## Decisions

- **Tab strip**: tabs keep their content width up to 190 px (ellipsis beyond),
  the strip scrolls horizontally inside itself, the active tab scrolls into
  view, `+` and the right-pane button stay pinned at the end.
- **Overflow list**: a「全部标签」button appears next to `+` only when the strip
  overflows; it opens a searchable list (icon, title, state) with switch and
  close per row.
- **Persistence**: open tabs (keys) and the active key are saved in
  `localStorage` (`prakta-tabs`) and restored on load when the hash is a bare
  default (`home`); any other hash (deep link or `?tabs=`) wins.
- **Plugin detail**: two-column layout at ≥ 1000 px (main + 280 px side), single
  column below. Header: 44 px icon, name, kind + 自带 tags, one-line description,
  status pill and switch on the right (error text under the header in error
  colour). Main column: type-specific blocks (消息分配 for channels; 默认 +
  安装位置 for workers), then server sections (skipping `设置` and `清单声明`),
  then the settings form. Side column: 「提供的能力」 from `清单声明` (or the
  plugin's `brings`), 发行信息, and 检查更新 / 卸载 actions at the bottom;
  the confirming 卸载 button turns red.
- **Settings form**: sections are deduplicated (a `设置` section is dropped when
  the form renders its own 设置 heading); field title falls back to `key` only
  when neither `title` nor `label` exists.
- **Market**: cards show icon, name, result type tag, description and a primary
  安装 button (已安装 as a quiet state); no repeated source line. Installed
  plugins are a compact list (icon, name, kind, state) instead of large cards.
  Detail page: header with 安装, 「提供的能力」, 「安装后需配置」, 版本信息.
- **Detail bugs**: listed in the Plan; each is a CSS/markup fix with no
  behaviour change beyond the display defect.

## Plan

### Tabs
- [x] Tabs.tsx: `role="tablist"`, non-shrinking tabs (min-content up to 190 px),
      inner scroll container, active tab `scrollIntoView`, pinned end controls
- [x] Tabs.tsx: overflow detection (ResizeObserver on strip and list) +
      「全部标签」popover with filter, go, close
- [x] Shell.tsx: persist `{tabs, active}` in `localStorage`, restore on boot
- [x] tabs.css + tests (Tabs.test.tsx, Shell.test.tsx)

### Plugins
- [x] Plugins.tsx: new `PluginPage` (header + main + side columns)
- [x] Plugins.tsx: new market grid cards, installed list, `MarketDetail`
- [x] PluginsView.tsx: mapping (capabilities from sections/brings, sections
      dedupe, settings title/label fallback)
- [x] PluginSettingsForm.tsx + mock handlers: `title ?? label`
- [x] plugins.css + tests (PluginsView.test.tsx, screens.spec.ts)

### Detail fixes
- [x] `.body[data-sk="new"], .body[data-sk="new:project"], .body[data-sk="newbot"]...`:
      make the 新建对话 page's `.newv` actually fill and centre (body becomes
      flex column for these views)
- [x] usage.css: mobile `.figs.two` spans full width per row
- [x] settings.css: mobile `.srow` labels don't wrap to two lines; long `.d`
      notes wrap/ellipsize cleanly
- [x] plugins.css: mobile skill page — stack tree above editor
- [x] documents.css: mobile `.docv .dh` wraps controls instead of squashing
- [x] responsive.css: mobile `.chead` keeps its controls inside the content
      width (no horizontal overflow)
- [x] mock handlers: resolve `branch:<project>/<branch>` terminal ids like the
      server's `_branch_terminal` (the stale "终端打开失败" came from the mock,
      not the shell)
- [x] About page: raw `unknown` values and statuses render as `—` (a failed
      backup status still shows without a timestamp)
- [x] e2e screens.spec.ts updates for new plugin selectors

## Acceptance criteria

- With 21 tabs at 1440 px every tab shows a readable title (min 60 px) and the
  strip does not overflow the page; at 1000 px the strip scrolls internally and
  `+` stays visible.
- 「全部标签」 appears only on overflow and can switch and close any tab.
- Reloading restores open tabs and the active one.
- Plugin detail: real-server shape (only `清单声明`) shows capabilities in the
  side column, no duplicated 设置 heading, no raw setting keys, no clipped
  version on mobile; 卸载 confirm is red.
- Market: no repeated source line on cards; installed plugins are a compact list.
- All detail fixes verified by screenshot at 1440 and 390 px.
- `scripts/check.sh` green.

## Risks

- Restoring tabs must not resurrect a dead workspace route as active when the
  hash names a different tab; unknown keys are dropped on restore.
- Two-column plugin layout must collapse below 1000 px and inside the narrow
  centre pane when the right pane is open.

## Progress log

- 2026-12-22: baseline `scripts/check.sh` green; spec created.
- 2026-12-22: tabs (overflow strip, 全部标签 list, tablist role, localStorage restore) done; unit + e2e green.
- 2026-12-22: plugin detail two-column layout, side capabilities card, market cards + installed list, market detail header, settings title/title-vs-label fix, uninstall danger style done.
- 2026-12-22: detail fixes done (new view centring, usage figs.two mobile, settings row wrap + kv mobile, skills mobile stack, doc header wrap, mobile chead, mock branch terminal, About unknown dashes).
- 2026-12-22: friction — `.mitem .st` collided with the global state-glyph `.st` (14px); renamed to `.mstate`. A first mobile `.srow.kv{flex-wrap:nowrap}` toggle broke kv rows at desktop; dropped it.
- 2026-12-22: fresh-context review → revise: plugin grid collapsed by viewport only (now container query on `.plugin-detail`), active tab not restored (now saved), active-tab reveal fought manual scroll (now keyed on tab-key signature), About hid a failed backup without timestamp, header kind restored, ledger corrected.
