import { useMemo, useState, type ReactNode } from "react";
import type { PluginSettings } from "../api/types";
import { buildSettingsBody, configuredSecrets, initialFormValues, type FormValues } from "../plugins/form";
import { Button, Toggle } from "./controls";

type Field = Record<string, unknown>;

const keyOf = (f: Field) => String(f.key);
const titleOf = (f: Field) => String(f.title ?? f.label ?? f.key);

/** The settings a plugin cannot work without: every required one, or all when none is marked. */
export function requiredFields(settings: PluginSettings): { fields: Field[]; secrets: Field[] } {
  const fields = (settings.fields ?? []) as Field[];
  const secrets = (settings.secret_fields ?? []) as Field[];
  const required = { fields: fields.filter((f) => f.required), secrets: secrets.filter((f) => f.required) };
  return required.fields.length + required.secrets.length ? required : { fields, secrets };
}

/**
 * Manifest-generated settings form. Non-secret values come from
 * `settings.values`; secret fields render blank password inputs and never
 * receive an echoed value (the API contract never returns them).
 */
export function PluginSettingsForm({
  id,
  settings,
  only,
  saving,
  onSave,
}: {
  /** Set when the submit button is outside the form. */
  id?: string;
  settings: PluginSettings;
  /** Ask for just these; the rest keep their values. */
  only?: { fields: Field[]; secrets: Field[] };
  saving?: boolean;
  onSave: (body: Record<string, unknown>) => void;
}) {
  const fields = useMemo(() => (settings.fields ?? []) as Field[], [settings.fields]);
  const secrets = useMemo(() => (settings.secret_fields ?? []) as Field[], [settings.secret_fields]);
  const configured = useMemo(() => configuredSecrets(secrets, settings.secrets_configured), [secrets, settings.secrets_configured]);
  const [values, setValues] = useState<FormValues>(() => initialFormValues(fields, settings.values));
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [cleared, setCleared] = useState<ReadonlySet<string>>(new Set());
  const [asked, setAsked] = useState(false);
  const shownFields = only?.fields ?? fields;
  const shownSecrets = only?.secrets ?? secrets;
  if (!shownFields.length && !shownSecrets.length) return null;

  const set = (key: string, v: string | number | boolean) => setValues((prev) => ({ ...prev, [key]: v }));
  const setClear = (key: string, on: boolean) =>
    setCleared((prev) => {
      const next = new Set(prev);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });
  // Only the dialog insists: on the plugin's page an unfinished form may be saved.
  const lacks = (f: Field, secret: boolean) => {
    if (!only || !f.required) return false;
    const key = keyOf(f);
    return secret ? !typed[key]?.trim() && !configured.has(key) : values[key] === "";
  };
  const problem = (f: Field, secret: boolean) => (asked && lacks(f, secret) ? "这一项要填" : null);

  return (
    <form
      id={id}
      className="fields"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        setAsked(true);
        const missing = shownFields.find((f) => lacks(f, false)) ?? shownSecrets.find((f) => lacks(f, true));
        if (missing) {
          (e.currentTarget.elements.namedItem(keyOf(missing)) as HTMLElement | null)?.focus();
          return;
        }
        onSave(buildSettingsBody(fields, secrets, values, typed, cleared));
      }}
    >
      {shownFields.map((f) => (
        <FieldRow key={keyOf(f)} field={f} problem={problem(f, false)}>
          <SettingInput field={f} value={values[keyOf(f)] ?? ""} onChange={(v) => set(keyOf(f), v)} />
        </FieldRow>
      ))}
      {shownSecrets.map((f) => {
        const key = keyOf(f);
        const isSet = configured.has(key);
        const clearing = cleared.has(key);
        return (
          <FieldRow
            key={key}
            field={f}
            problem={problem(f, true)}
            state={clearing ? <span className="errt">保存后清除</span> : isSet ? <span className="okt">已填</span> : null}
          >
            <input
              className="input"
              type="password"
              name={key}
              autoComplete="new-password"
              aria-label={titleOf(f)}
              placeholder={clearing ? "保存后清除" : isSet ? "不改就留空" : ""}
              value={typed[key] ?? ""}
              onChange={(e) => {
                setTyped((p) => ({ ...p, [key]: e.target.value }));
                if (e.target.value) setClear(key, false);
              }}
            />
            {isSet && !only ? (
              <Button
                type="button"
                size="sm"
                variant="quiet"
                onClick={() => {
                  setTyped((p) => ({ ...p, [key]: "" }));
                  setClear(key, !clearing);
                }}
              >
                {clearing ? "取消清除" : "清除"}
              </Button>
            ) : null}
          </FieldRow>
        );
      })}
      {id ? null : (
        <div className="fieldacts">
          <Button type="submit" disabled={saving}>
            {saving ? "正在保存" : "保存设置"}
          </Button>
        </div>
      )}
    </form>
  );
}

function FieldRow({
  field,
  state,
  problem,
  children,
}: {
  field: Field;
  state?: ReactNode;
  problem: string | null;
  children: ReactNode;
}) {
  const about = typeof field.description === "string" ? field.description : "";
  return (
    <div className={`field${field.type === "text" ? " tall" : ""}`}>
      <span className="x">
        {titleOf(field)}
        {state}
        {about ? <small>{about}</small> : null}
        {problem ? (
          <small className="errt" role="alert">
            {problem}
          </small>
        ) : null}
      </span>
      <span className="ctl">{children}</span>
    </div>
  );
}

function SettingInput({
  field,
  value,
  onChange,
}: {
  field: Field;
  value: string | number | boolean;
  onChange: (value: string | number | boolean) => void;
}) {
  const common = { name: keyOf(field), "aria-label": titleOf(field) };
  const options = (field.options ?? []) as Array<{ value: string | number | boolean; label: string }>;
  switch (field.type) {
    case "boolean":
      return <Toggle on={!!value} onChange={onChange} label={titleOf(field)} />;
    case "choice":
      return (
        <select className="input" {...common} value={String(value)} onChange={(e) => onChange(e.target.value)}>
          {options.some((o) => String(o.value) === String(value)) ? null : <option value={String(value)}>没选</option>}
          {options.map((o) => (
            <option key={String(o.value)} value={String(o.value)}>
              {o.label}
            </option>
          ))}
        </select>
      );
    case "text":
      return <textarea className="input" {...common} rows={3} value={String(value)} onChange={(e) => onChange(e.target.value)} />;
    default:
      return (
        <input
          className="input"
          {...common}
          type={field.type === "number" ? "number" : "text"}
          value={String(value)}
          onChange={(e) => onChange(field.type === "number" ? Number(e.target.value) : e.target.value)}
        />
      );
  }
}
