import { useState, type ReactNode } from "react";
import { useAgents, useBindings, useMachines, useModels, useProjects } from "../api/queries";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { IconButton, Pick, Segmented, Switch } from "./controls";
import { BotMark } from "./marks";
import type { MenuEntry } from "./Menu";
import { Row } from "./rows";

type RefType = "bot" | "project" | "machine" | "model" | "chat";
type Value = string | number | boolean;

/** Something to fill in, as plugins declare it (`Field` in `schemas/plugin.schema.json`). */
export interface Field {
  key: string;
  title: string;
  description?: string;
  type: "string" | "text" | "number" | "boolean" | "choice" | "time" | "list" | "secret" | RefType;
  options?: Array<{ value: Value; label: string }>;
  default?: unknown;
  required?: boolean;
  /** What a `list` holds. */
  of?: "string" | RefType;
  placeholder?: string;
  /** A `secret` that is stored already; its value is never shown. */
  stored?: boolean;
}

interface Choice {
  value: string;
  label: string;
  icon?: ReactNode;
  detail?: string;
}

const REFS: readonly string[] = ["bot", "project", "machine", "model", "chat"];

/** The things of Prakta a field can name. */
function useChoices(type: string): Choice[] {
  const bots = useAgents().data?.items;
  const projects = useProjects().data?.items;
  const machines = useMachines().data?.items;
  const models = useModels().data?.models;
  const bindings = useBindings().data?.items;
  switch (type) {
    case "bot":
      return (bots ?? []).map((b) => ({ value: b.id, label: b.name, icon: <BotMark bot={b} /> }));
    case "project":
      return (projects ?? []).map((p) => ({ value: p.id, label: p.id, icon: <Icon name="folder" /> }));
    case "machine":
      return (machines ?? []).map((m) => ({ value: m.id, label: m.name, icon: <Icon name="server" /> }));
    case "model":
      return (models ?? []).map((m) => ({ value: m.id, label: m.title }));
    case "chat":
      return (bindings ?? [])
        .filter((b) => b.chat_id)
        .map((b) => ({ value: `${b.channel}:${b.chat_id}`, label: b.chat_title || b.chat_id! }));
    default:
      return [];
  }
}

/** What a field holds before anyone filled it in. */
function emptyOf(field: Field): unknown {
  if (field.default !== undefined) return field.default;
  if (field.type === "boolean") return false;
  return field.type === "list" ? [] : "";
}

export function initialValues(fields: readonly Field[], values: Record<string, unknown> = {}): Record<string, unknown> {
  return Object.fromEntries(fields.map((f) => [f.key, values[f.key] ?? emptyOf(f)]));
}

/** Fields without a value, a stored secret not among them. */
export function blankFields(fields: readonly Field[], values: Record<string, unknown>): Field[] {
  return fields.filter((f) => {
    const v = values[f.key];
    return !f.stored && (v == null || v === "" || (Array.isArray(v) && !v.length));
  });
}

/** Required fields without a value. */
export const missingFields = (fields: readonly Field[], values: Record<string, unknown>) => blankFields(fields, values).filter((f) => f.required);

/**
 * One field with its label. Text is handed over when the box is left or Enter
 * is pressed, everything else at once; `live` hands over every keystroke.
 */
export function FieldRow({
  field,
  value,
  onChange,
  problem,
  live,
}: {
  field: Field;
  value: unknown;
  onChange: (value: unknown) => void;
  problem?: string | null;
  live?: boolean;
}) {
  const about = problem ? <span className="bad">{problem}</span> : field.description;
  if (field.type === "text") {
    return (
      <div className="row tall">
        <span className="x">
          <span>{field.title}</span>
          {about ? <small>{about}</small> : null}
        </span>
        <TextInput field={field} value={value} onChange={onChange} live={live} />
      </div>
    );
  }
  return (
    <Row title={field.title} about={about}>
      <FieldControl field={field} value={value} onChange={onChange} live={live} />
    </Row>
  );
}

function FieldControl({ field, value, onChange, live }: { field: Field; value: unknown; onChange: (v: unknown) => void; live?: boolean }) {
  if (field.type === "boolean") return <Switch on={!!value} label={field.title} onChange={onChange} />;
  if (field.type === "secret") return <SecretInput field={field} value={value} onChange={onChange} live={live} />;
  if (field.type === "list") return <ListInput field={field} value={value} onChange={onChange} />;
  if (field.type === "choice") return <ChoiceInput field={field} value={value} onChange={onChange} />;
  if (REFS.includes(field.type)) return <RefInput field={field} value={value} onChange={onChange} />;
  return <TextInput field={field} value={value} onChange={onChange} live={live} />;
}

function TextInput({ field, value, onChange, live }: { field: Field; value: unknown; onChange: (v: unknown) => void; live?: boolean }) {
  const given = value == null ? "" : String(value);
  const [typed, setTyped] = useState(given);
  const [seen, setSeen] = useState(given);
  // What is saved elsewhere replaces what stands here, unless it is being typed over.
  if (given !== seen) {
    setSeen(given);
    setTyped(given);
  }
  const parse = (text: string) => (field.type === "number" ? (text === "" ? "" : Number(text)) : text);
  const commit = () => {
    if (!live && typed !== given) onChange(parse(typed));
  };
  const shared = {
    name: field.key,
    value: typed,
    placeholder: field.placeholder,
    "aria-label": field.title,
    onChange: (e: { target: { value: string } }) => {
      setTyped(e.target.value);
      if (live) onChange(parse(e.target.value));
    },
    onBlur: commit,
  };
  if (field.type === "text") return <textarea className="in" rows={3} {...shared} />;
  return (
    <input
      className={field.type === "number" ? "in num" : "in"}
      type={field.type === "number" ? "number" : field.type === "time" ? "time" : "text"}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !e.nativeEvent.isComposing) commit();
      }}
      {...shared}
    />
  );
}

function SecretInput({ field, value, onChange, live }: { field: Field; value: unknown; onChange: (v: unknown) => void; live?: boolean }) {
  const [typed, setTyped] = useState(value ? String(value) : "");
  const commit = () => {
    if (live || !typed.trim()) return;
    onChange(typed.trim());
    setTyped("");
  };
  return (
    <>
      <input
        className="in"
        type="password"
        name={field.key}
        autoComplete="new-password"
        value={typed}
        placeholder={field.stored ? "已设置，输入新值可替换" : field.placeholder}
        aria-label={field.title}
        onChange={(e) => {
          setTyped(e.target.value);
          if (live) onChange(e.target.value.trim());
        }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) commit();
        }}
      />
      {field.stored && !live ? <IconButton small icon="close" label={`清除${field.title}`} onClick={() => onChange("")} /> : null}
    </>
  );
}

function ChoiceInput({ field, value, onChange }: { field: Field; value: unknown; onChange: (v: unknown) => void }) {
  const shell = useShell();
  const options = field.options ?? [];
  // A handful of short words is quicker to read side by side than in a menu.
  if (options.length <= 3 && options.every((o) => o.label.length <= 6)) {
    return (
      <Segmented
        label={field.title}
        options={options.map((o) => [String(o.value), o.label] as const)}
        value={String(value)}
        onChange={(v) => onChange(options.find((o) => String(o.value) === v)!.value)}
      />
    );
  }
  const now = options.find((o) => String(o.value) === String(value));
  return (
    <Pick
      label={field.title}
      onOpen={(at) => shell.menu(at, options.map((o) => ({ label: o.label, on: o === now, run: () => onChange(o.value) })))}
    >
      <span className="el">{now?.label ?? "选择"}</span>
    </Pick>
  );
}

function RefInput({ field, value, onChange }: { field: Field; value: unknown; onChange: (v: unknown) => void }) {
  const shell = useShell();
  const choices = useChoices(field.type);
  const now = choices.find((c) => c.value === value);
  const entries: MenuEntry[] = [
    ...choices.map((c) => ({ label: c.label, icon: c.icon, on: c.value === value, run: () => onChange(c.value) })),
    ...(!field.required && value ? (["-", { label: "不指定", run: () => onChange("") }] as MenuEntry[]) : []),
  ];
  return (
    <Pick label={field.title} onOpen={(at) => shell.menu(at, entries, choices.length > 9 ? { find: "搜索" } : {})}>
      {now?.icon}
      <span className="el">{now?.label ?? (value ? String(value) : "选择")}</span>
    </Pick>
  );
}

function ListInput({ field, value, onChange }: { field: Field; value: unknown; onChange: (v: unknown) => void }) {
  const shell = useShell();
  const choices = useChoices(field.of ?? "string");
  const [typed, setTyped] = useState("");
  const items = Array.isArray(value) ? value.map(String) : [];
  const labelOf = (v: string) => choices.find((c) => c.value === v)?.label ?? v;
  const add = () => {
    const v = typed.trim();
    if (v && !items.includes(v)) onChange([...items, v]);
    setTyped("");
  };
  const rest = choices.filter((c) => !items.includes(c.value));
  return (
    <span className="chips">
      {items.map((v) => (
        <span key={v} className="tag">
          {labelOf(v)}
          <button type="button" aria-label={`移除 ${labelOf(v)}`} onClick={() => onChange(items.filter((x) => x !== v))}>
            <Icon name="close" />
          </button>
        </span>
      ))}
      {REFS.includes(field.of ?? "") ? (
        rest.length ? (
          <button
            type="button"
            className="tag add2"
            onClick={(e) =>
              shell.menu(
                e.currentTarget,
                rest.map((c) => ({ label: c.label, icon: c.icon, run: () => onChange([...items, c.value]) })),
                rest.length > 9 ? { find: "搜索" } : {},
              )
            }
          >
            <Icon name="plus" />
            添加
          </button>
        ) : null
      ) : (
        <input
          className="in item"
          name={field.key}
          value={typed}
          placeholder={field.placeholder ?? "输入后按回车添加"}
          aria-label={`${field.title}：添加`}
          onChange={(e) => setTyped(e.target.value)}
          onBlur={add}
          onKeyDown={(e) => {
            if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
            e.preventDefault();
            add();
          }}
        />
      )}
    </span>
  );
}
