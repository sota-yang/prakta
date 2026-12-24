import type { PluginSettings } from "../api/types";
import type { Field } from "../ui/fields";

/** Everything a plugin can have filled in; a secret says whether it is stored, never what it is. */
export function settingFields(settings: PluginSettings): Field[] {
  const secrets = (settings.secret_fields ?? []) as unknown as Array<Omit<Field, "type">>;
  return [
    ...((settings.fields ?? []) as unknown as Field[]),
    ...secrets.map((s) => ({ ...s, type: "secret" as const, stored: !!settings.secrets_configured?.includes(s.key) })),
  ];
}

/** What is saved: nothing for a stored secret left empty, as that keeps it. */
export const filledIn = (fields: readonly Field[], values: Record<string, unknown>): Record<string, unknown> =>
  Object.fromEntries(fields.filter((f) => f.type !== "secret" || values[f.key]).map((f) => [f.key, values[f.key]]));
