import type { SetupKind } from "../api/types";
import { path } from "../frame/route";

/** The page of what a setup conversation is about; null for any other conversation. */
export function setupHome(sessionId: string): string | null {
  const [, kind, id] = /^setup-(bot|plugin|skill)-(.+)$/s.exec(sessionId) ?? [];
  if (!kind || !id) return null;
  return { bot: path("b", id, "soul"), plugin: path("plugins", id), skill: path("skills", id) }[kind as SetupKind];
}
