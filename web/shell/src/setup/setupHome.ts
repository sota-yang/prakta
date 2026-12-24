import type { Subject } from "../api/setup";
import type { SetupKind } from "../api/types";
import { path } from "../frame/route";

/** The page of a thing that is set up; its setup conversation stands beside it. */
export const pageOfSubject = ({ kind, id }: Subject): string =>
  ({ bot: path("b", id, "soul"), plugin: path("plugins", id), skill: path("skills", id) })[kind];

/** The page of what a setup conversation is about; null for any other conversation. */
export function setupHome(sessionId: string): string | null {
  const [, kind, id] = /^setup-(bot|plugin|skill)-(.+)$/s.exec(sessionId) ?? [];
  return kind && id ? pageOfSubject({ kind: kind as SetupKind, id }) : null;
}
