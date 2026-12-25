import { api, must } from "./client";
import type { components } from "./schema.gen";

export type Picture = components["schemas"]["Picture"];
export type SentPicture = components["schemas"]["SentPicture"];

/** Keeps a picture for a message to a session, or to one that is yet to begin. */
export async function sendPicture(file: File, sessionId?: string): Promise<SentPicture> {
  return must(
    await api.POST("/api/pictures", {
      params: { query: { name: file.name, ...(sessionId ? { session_id: sessionId } : {}) } },
      headers: { "Content-Type": "application/octet-stream" },
      body: (await file.arrayBuffer()) as unknown as string,
      bodySerializer: (bytes) => bytes,
    }),
  );
}
