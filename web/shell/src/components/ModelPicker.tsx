import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { QuickTier } from "../api/types";
import {
  EFFORT_TEXT,
  TIER_TEXT,
  findModel,
  fitEffort,
  modelLabel,
  tierOf,
  tierValue,
  type ModelSource,
  type ModelValue,
} from "../app/modelChoice";
import { useShell } from "../app/shellContext";
import { Icon } from "../icons";
import { BrandMark } from "../icons/brand";
import { Button, ChevronDown } from "./controls";

/**
 * The model button. In simple mode it offers the quick tiers first and leads
 * on to the full picker; in pro mode, or without tiers, it opens that at once.
 */
export function ModelButton({
  sources,
  value,
  tiers = [],
  note,
  variant = "chip",
  onChange,
}: {
  sources: ModelSource[];
  value: ModelValue | null;
  tiers?: QuickTier[];
  /** When a new choice takes effect. */
  note?: string;
  variant?: "chip" | "button";
  onChange: (value: ModelValue) => void;
}) {
  const shell = useShell();
  const ref = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const usable = tiers.filter((t) => sources.some((s) => s.id === t.worker));
  const tier = shell.pro ? undefined : tierOf(usable, value);
  const label = tier ? TIER_TEXT[tier.tier].name : modelLabel(sources, value);
  const pick = (el: HTMLElement) => {
    if (shell.pro || !usable.length) {
      setOpen(true);
      return;
    }
    shell.menu(el, [
      ...usable.map((t) => ({
        label: TIER_TEXT[t.tier].name,
        detail: TIER_TEXT[t.tier].about,
        checked: t === tier,
        onPick: () => onChange(tierValue(t)),
      })),
      { divider: true },
      { icon: <Icon name="model" />, label: "选具体的模型和思考强度", onPick: () => setOpen(true) },
    ]);
  };
  return (
    <>
      <button
        ref={ref}
        type="button"
        className={variant === "chip" ? "pick modelchip" : "btn sm modelchip"}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`模型：${label}`}
        title="模型和思考强度"
        onClick={(e) => (open ? setOpen(false) : pick(e.currentTarget))}
      >
        <span className="el">{label}</span>
        <ChevronDown />
      </button>
      {open ? (
        <ModelPicker
          anchor={ref}
          sources={sources}
          value={value}
          note={note}
          onChange={onChange}
          onClose={() => setOpen(false)}
        />
      ) : null}
    </>
  );
}

/** Every model by where it comes from, with the efforts of the chosen one. */
export function ModelPicker({
  anchor,
  sources,
  value,
  note,
  onChange,
  onClose,
}: {
  anchor: React.RefObject<HTMLElement | null>;
  sources: ModelSource[];
  value: ModelValue | null;
  note?: string;
  onChange: (value: ModelValue) => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    const place = () => {
      const el = ref.current;
      const from = anchor.current?.getBoundingClientRect();
      if (!el || !from) return;
      const { offsetWidth: w, offsetHeight: h } = el;
      const below = from.bottom + 6 + h <= window.innerHeight - 8;
      const above = from.top - 6 - h;
      setAt({
        left: Math.max(8, Math.min(from.right - w, window.innerWidth - w - 8)),
        top: below ? from.bottom + 6 : above >= 8 ? above : Math.max(8, window.innerHeight - h - 8),
      });
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [anchor]);

  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  }, [onClose]);
  useEffect(() => {
    const opener = anchor.current;
    ref.current?.querySelector<HTMLInputElement>("input")?.focus();
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!ref.current?.contains(t) && !opener?.contains(t)) close.current();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close.current();
    };
    const onHash = () => close.current();
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("hashchange", onHash);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("hashchange", onHash);
      if (opener?.isConnected) opener.focus();
    };
  }, [anchor]);

  const q = query.trim().toLowerCase();
  const groups = sources
    .map((s) => ({ ...s, models: s.models.filter((m) => !q || `${m.name} ${m.id}`.toLowerCase().includes(q)) }))
    .filter((s) => s.models.length);
  const model = findModel(sources, value);
  const source = sources.find((s) => s.id === value?.source);
  const efforts = model?.efforts ?? [];
  const level = value?.effort ? efforts.indexOf(value.effort) : -1;

  const step = (e: React.KeyboardEvent, buttons: string, back: string, next: string) => {
    if (e.key !== back && e.key !== next) return;
    const list = [...(ref.current?.querySelectorAll<HTMLButtonElement>(buttons) ?? [])];
    if (!list.length) return;
    e.preventDefault();
    const i = list.indexOf(document.activeElement as HTMLButtonElement);
    list[i < 0 ? 0 : (i + (e.key === next ? 1 : list.length - 1)) % list.length]?.focus();
  };

  return createPortal(
    <div
      ref={ref}
      className="popover modelpicker"
      role="dialog"
      aria-label="选择模型"
      style={at ?? { visibility: "hidden" }}
      onKeyDown={(e) => step(e, ".modellist .mi", "ArrowUp", "ArrowDown")}
    >
      <div className="modelside">
        <label className="modelsearch">
          <Icon name="search" />
          <input value={query} placeholder="搜索模型" aria-label="搜索模型" onChange={(e) => setQuery(e.target.value)} />
        </label>
        <div className="modellist">
          {groups.map((s) => (
            <div key={s.id} role="group" aria-label={s.label}>
              <div className="g">{s.note ? `${s.label}，${s.note}` : s.label}</div>
              {s.models.map((m) => {
                const on = s.id === value?.source && m.id === value.model;
                return (
                  <button
                    key={m.id}
                    type="button"
                    className={`mi${on ? " on" : ""}`}
                    aria-pressed={on}
                    onClick={() => onChange({ source: s.id, model: m.id, effort: fitEffort(m, value?.effort) })}
                  >
                    {s.icon ? <BrandMark name={s.icon} /> : null}
                    <span className="el">{m.name}</span>
                    {on ? <Icon name="tick" className="ck" /> : null}
                  </button>
                );
              })}
            </div>
          ))}
          {groups.length ? null : <div className="g">没有找到「{query.trim()}」</div>}
        </div>
      </div>
      <div className="modeldetail">
        <h3>{model?.name ?? value?.model ?? "还没有选"}</h3>
        {model && model.name !== model.id ? <span className="modelid">{model.id}</span> : null}
        <p>
          {model?.description}
          {model?.description && source?.icon ? <br /> : null}
          {source?.icon ? `由 ${source.label} 提供` : null}
        </p>
        {efforts.length ? (
          <div className="effort">
            <div className="efforthead">思考强度</div>
            <div
              className="effortbars"
              role="radiogroup"
              aria-label="思考强度"
              onKeyDown={(e) => step(e, ".effortbars button", "ArrowLeft", "ArrowRight")}
            >
              {efforts.map((e, i) => (
                <button
                  key={e}
                  type="button"
                  role="radio"
                  aria-checked={e === value?.effort}
                  className={i <= level ? "filled" : undefined}
                  onClick={() => value && onChange({ ...value, effort: e })}
                >
                  <i style={{ height: 10 + i * 7 }} />
                  {EFFORT_TEXT[e].name}
                </button>
              ))}
            </div>
            <div className="effortabout">{value?.effort ? EFFORT_TEXT[value.effort].about : "由模型自己决定。"}</div>
          </div>
        ) : model ? (
          <p className="dim">这个模型没有思考强度可调。</p>
        ) : null}
        <div className="modelfoot">
          <span>{note}</span>
          <Button size="sm" variant="pri" onClick={onClose}>
            完成
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
