import createClient, { type Middleware } from "openapi-fetch";
import type { paths } from "./schema.gen";

/**
 * Auth state shared by the HTTP client, the live socket and the UI. Any 401
 * outside `/api/auth/*` flips it to `out`; a successful login flips it back.
 */
type AuthStatus = "unknown" | "in" | "out";

let authStatus: AuthStatus = "unknown";
const authListeners = new Set<() => void>();

export const authState = {
  get: (): AuthStatus => authStatus,
  set(next: AuthStatus) {
    if (next === authStatus) return;
    authStatus = next;
    authListeners.forEach((l) => l());
  },
  subscribe(listener: () => void) {
    authListeners.add(listener);
    return () => {
      authListeners.delete(listener);
    };
  },
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    /** The error body's `details` (e.g. the files a merge refusal names). */
    readonly details: Array<Record<string, unknown>> = [],
  ) {
    super(message);
  }
}

const authRedirect: Middleware = {
  onResponse({ request, response }) {
    const path = new URL(request.url, window.location.href).pathname;
    if (response.status === 401 && !path.startsWith("/api/auth/")) {
      authState.set("out");
    }
    return response;
  },
};

function makeClient() {
  const c = createClient<paths>({
    baseUrl: window.location.origin,
    credentials: "same-origin",
    // Resolved at call time so test doubles that replace fetch are honoured.
    fetch: (req: Request) => globalThis.fetch(req),
  });
  c.use(authRedirect);
  return c;
}

export const api = makeClient();

/** Unwraps an openapi-fetch result: data, or a thrown ApiError. */
export function must<T>(r: { data?: T; error?: unknown; response: Response }): T {
  if (r.error !== undefined || r.data === undefined) {
    const err = r.error as
      | { error?: { code?: string; message?: string; details?: Array<Record<string, unknown>> } }
      | undefined;
    throw new ApiError(
      r.response.status,
      err?.error?.code ?? String(r.response.status),
      err?.error?.message ?? r.response.statusText,
      err?.error?.details ?? [],
    );
  }
  return r.data;
}

/** For calls that answer with nothing (204): throws what `must` throws. */
export function done(r: { error?: unknown; response: Response }): void {
  if (!r.response.ok) must({ error: r.error ?? {}, response: r.response });
}
