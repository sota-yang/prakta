// The mock's only data source: schemas/examples (one file per operation and
// param set). `<operationId>__<key>.json` answers the request whose path
// params joined by "-" equal <key>; `<operationId>.json` is the fallback.
const files = import.meta.glob("../../../../schemas/examples/*.json", {
  eager: true,
  import: "default",
}) as Record<string, unknown>;

const liveFiles = import.meta.glob("../../../../schemas/examples/live/*.json", {
  eager: true,
  import: "default",
}) as Record<string, unknown>;

export interface ExampleSet {
  fallback?: unknown;
  byKey: Map<string, unknown>;
}

const index = new Map<string, ExampleSet>();
for (const [path, data] of Object.entries(files)) {
  const name = path.split("/").pop()!.replace(/\.json$/, "");
  if (name === "manifest") continue;
  const [op, key] = name.split("__") as [string, string | undefined];
  let set = index.get(op);
  if (!set) {
    set = { byKey: new Map() };
    index.set(op, set);
  }
  if (key === undefined) set.fallback = data;
  else set.byKey.set(key, data);
}

/** A deep copy, so the mock's mutable state never edits the imported module. */
export function clone<T>(x: T): T {
  return structuredClone(x);
}

export function example<T = unknown>(op: string, key?: string): T | undefined {
  const set = index.get(op);
  if (!set) return undefined;
  if (key !== undefined && set.byKey.has(key)) return clone(set.byKey.get(key) as T);
  if (key !== undefined && !fallbackFits(set.fallback, key)) return undefined;
  return set.fallback === undefined ? undefined : clone(set.fallback as T);
}

export function exampleKeys(op: string): string[] {
  return [...(index.get(op)?.byKey.keys() ?? [])];
}

/** The fallback example only answers for the subject it describes, if it names one. */
function fallbackFits(data: unknown, key: string): boolean {
  if (!data || typeof data !== "object") return true;
  const d = data as Record<string, unknown>;
  for (const f of ["id", "session_id", "path"] as const) {
    if (typeof d[f] === "string") return d[f] === key || key.endsWith(`-${d[f] as string}`);
  }
  return true;
}

export function liveExample<T = unknown>(name: string): T | undefined {
  const hit = Object.entries(liveFiles).find(([p]) => p.endsWith(`/${name}.json`));
  return hit ? clone(hit[1] as T) : undefined;
}
