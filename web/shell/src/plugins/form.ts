// Manifest-driven plugin settings form (Decision 26). The manifest's
// `settings` declarations describe fields; secrets are declared separately
// and their values are never returned by the API. This module is pure so the
// form generation and the secret non-echo rule are unit-testable.

export interface SettingField {
  key: string;
  title: string;
  description?: string;
  type: "string" | "number" | "boolean" | "choice" | "text";
  options?: Array<{ value: string | number | boolean; label: string }>;
  default?: unknown;
  required?: boolean;
}

export interface SecretField {
  key: string;
  title: string;
  description?: string;
  required?: boolean;
}

export type FormValues = Record<string, string | number | boolean>;

/**
 * Initial values: saved non-secret values first, then manifest defaults for
 * missing keys. Secret fields are intentionally absent — the API never
 * echoes them and the form starts blank with a "已配置" hint.
 */
export function initialFormValues(
  fields: Array<Record<string, unknown>> | undefined,
  values: Record<string, unknown> | undefined,
): FormValues {
  const out: FormValues = {};
  for (const f of fields ?? []) {
    const key = String(f.key ?? "");
    if (!key) continue;
    const v = values?.[key];
    if (v !== undefined && (typeof v === "string" || typeof v === "number" || typeof v === "boolean")) {
      out[key] = v;
    } else if (f.default !== undefined && (typeof f.default === "string" || typeof f.default === "number" || typeof f.default === "boolean")) {
      out[key] = f.default;
    } else if (f.type === "boolean") {
      out[key] = false;
    } else if (f.type === "number") {
      out[key] = 0;
    } else {
      out[key] = "";
    }
  }
  return out;
}

/** Keys the form should submit: every declared setting plus any typed secret. */
export function buildSettingsBody(
  fields: Array<Record<string, unknown>> | undefined,
  secrets: Array<Record<string, unknown>> | undefined,
  values: FormValues,
  secretInputs: Record<string, string>,
  clearSecrets: ReadonlySet<string> = new Set(),
): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  for (const f of fields ?? []) {
    const key = String(f.key ?? "");
    if (!key) continue;
    const type = String(f.type ?? "string");
    let v: unknown = values[key] ?? "";
    if (type === "number") v = v === "" ? null : Number(v);
    body[key] = v;
  }
  for (const s of secrets ?? []) {
    const key = String(s.key ?? "");
    const v = secretInputs[key];
    const typed = !!v && v.trim() !== "";
    // A blank input normally preserves the stored secret. Explicit clear is
    // the only case that submits "", which the backend deletes.
    if (!key) continue;
    if (clearSecrets.has(key)) body[key] = "";
    else if (typed) body[key] = v;
  }
  return body;
}

/** Secret keys the server reports as configured, intersected with declared secrets. */
export function configuredSecrets(
  secrets: Array<Record<string, unknown>> | undefined,
  configured: string[] | undefined,
): Set<string> {
  const declared = new Set((secrets ?? []).map((s) => String(s.key ?? "")));
  return new Set((configured ?? []).filter((k) => declared.has(k)));
}

/**
 * Market order: not-installed first, preserving the source listing order
 * (marketplace.json order is curated); installed entries keep their order
 * after them. Stable across sorts.
 */
export function sortMarket<T extends { installed?: boolean }>(items: T[]): T[] {
  return items
    .map((item, index) => ({ item, index }))
    .sort((a, b) => Number(!!a.item.installed) - Number(!!b.item.installed) || a.index - b.index)
    .map((x) => x.item);
}
