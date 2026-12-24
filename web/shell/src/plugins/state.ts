import type { Plugin } from "../api/types";

/** `off` also while something it needs is not filled in; `problem`: it was turned on, and does not work now. */
type PluginState = "off" | "problem" | "on";

export function stateOf(p: Plugin): PluginState {
  if (!p.enabled || p.needs_configuration) return "off";
  return p.error ? "problem" : "on";
}

/** Why it does not work, for the owner; the loader's own words are in the plugin's page, further down. */
export function problemOf(p: Plugin): string {
  if (p.needs_configuration) return "缺少必填设置";
  return p.sub && /[㐀-鿿]/.test(p.sub) ? p.sub : "启动失败";
}

/** Why a page of its shows nothing. */
export function noContent(error: string | null | undefined): string {
  const why = error?.trim().split("\n")[0]!.replace(/[。.!！]+$/, "");
  return why ? `加载失败：${why}` : "加载失败";
}

/** Neither part of Prakta nor from a market: written here. */
export const isOwn = (p: Plugin) => !p.bundled && !p.builtin && p.source !== "market";

/** Runs code Prakta's authors have not seen. */
export const isForeign = (p: Plugin) => !p.bundled && !p.builtin;
