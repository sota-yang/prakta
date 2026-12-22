import { useMemo, useState } from "react";
import type { PluginSettings } from "../api/types";
import { Button, Toggle } from "./controls";
import { SettingsRow } from "./Settings";
import { buildSettingsBody, configuredSecrets, initialFormValues, type FormValues } from "../plugins/form";

function ManifestLabel({ title, description }: { title: string; description?: unknown }) {
  return (
    <span className="pfield">
      <span>{title}</span>
      {typeof description === "string" && description ? (
        <span className="phelp">{description}</span>
      ) : null}
    </span>
  );
}

/**
 * Manifest-generated settings form. Non-secret values come from
 * `settings.values`; secret fields render blank password inputs and never
 * receive an echoed value (the API contract never returns them).
 */
export function PluginSettingsForm({
  settings,
  saving,
  onSave,
}: {
  settings: PluginSettings;
  saving?: boolean;
  onSave: (body: Record<string, unknown>) => void;
}) {
  const fields = useMemo(() => (settings.fields ?? []) as Array<Record<string, unknown>>, [settings.fields]);
  const secrets = useMemo(() => (settings.secret_fields ?? []) as Array<Record<string, unknown>>, [settings.secret_fields]);
  const configured = useMemo(() => configuredSecrets(secrets, settings.secrets_configured), [secrets, settings.secrets_configured]);
  const [values, setValues] = useState<FormValues>(() => initialFormValues(fields, settings.values));
  const [secretInputs, setSecretInputs] = useState<Record<string, string>>({});
  const [clearSecrets, setClearSecrets] = useState<Record<string, boolean>>({});

  if (!fields.length && !secrets.length) return null;

  const set = (key: string, v: string | number | boolean) => setValues((prev) => ({ ...prev, [key]: v }));

  return (
    <>
      {fields.map((f) => {
        const key = String(f.key);
        const title = String(f.title ?? f.label ?? key);
        const type = String(f.type ?? "string");
        return (
          <SettingsRow
            key={key}
            label={<ManifestLabel title={title} description={f.description} />}
          >
            {type === "boolean" ? (
              <Toggle on={!!values[key]} onChange={(on) => set(key, on)} label={title} />
            ) : type === "choice" ? (
              <select
                className="pselect"
                aria-label={title}
                value={String(values[key] ?? "")}
                onChange={(e) => set(key, e.target.value)}
              >
                {((f.options ?? []) as Array<{ value: string | number | boolean; label: string }>).map((o) => (
                  <option key={String(o.value)} value={String(o.value)}>
                    {o.label}
                  </option>
                ))}
              </select>
            ) : type === "text" ? (
              <textarea
                className="ptext"
                aria-label={title}
                rows={3}
                value={String(values[key] ?? "")}
                onChange={(e) => set(key, e.target.value)}
              />
            ) : (
              <input
                className="pinput"
                type={type === "number" ? "number" : "text"}
                aria-label={title}
                value={String(values[key] ?? "")}
                onChange={(e) => set(key, type === "number" ? Number(e.target.value) : e.target.value)}
              />
            )}
          </SettingsRow>
        );
      })}
      {secrets.map((s) => {
        const key = String(s.key);
        const title = String(s.title ?? s.label ?? key);
        const isSet = configured.has(key);
        const clearing = !!clearSecrets[key];
        return (
          <SettingsRow
            key={key}
            label={<ManifestLabel title={title} description={s.description} />}
            status={
              clearing
                ? { text: "保存后清除", error: true }
                : isSet
                  ? { text: "已配置", ok: true }
                  : undefined
            }
          >
            <span className="psecret">
              <input
                className="pinput"
                type="password"
                autoComplete="new-password"
                aria-label={title}
                placeholder={clearing ? "保存后清除已存值" : isSet ? "留空表示不改" : "请输入"}
                value={secretInputs[key] ?? ""}
                onChange={(e) => {
                  setSecretInputs((p) => ({ ...p, [key]: e.target.value }));
                  if (e.target.value) setClearSecrets((p) => ({ ...p, [key]: false }));
                }}
              />
              {isSet ? (
                <Button
                  type="button"
                  size="sm"
                  variant="quiet"
                  onClick={() => {
                    setSecretInputs((p) => ({ ...p, [key]: "" }));
                    setClearSecrets((p) => ({ ...p, [key]: !clearing }));
                  }}
                >
                  {clearing ? "取消清除" : "清除"}
                </Button>
              ) : null}
            </span>
          </SettingsRow>
        );
      })}
      <div className="grp acts">
        <Button
          variant="pri"
          disabled={saving}
          onClick={() =>
            onSave(
              buildSettingsBody(
                fields,
                secrets,
                values,
                secretInputs,
                new Set(Object.keys(clearSecrets).filter((key) => clearSecrets[key])),
              ),
            )
          }
        >
          {saving ? "保存中…" : "保存设置"}
        </Button>
      </div>
    </>
  );
}
