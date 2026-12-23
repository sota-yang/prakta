import type { Agent, Effort, ModelsConfig, QuickTier, Tier, Worker, WorkerModel } from "../api/types";

/** Every effort, weakest first. A model names the ones it takes. */
export const EFFORTS: readonly Effort[] = ["minimal", "low", "medium", "high", "xhigh", "max", "ultra"];

export const EFFORT_TEXT: Record<Effort, { name: string; about: string }> = {
  minimal: { name: "最低", about: "几乎不想，直接回答。适合一句话的小事。" },
  low: { name: "低", about: "想一下就做，最快。适合小改动和问答。" },
  medium: { name: "中", about: "先理清步骤再动手。大多数事情够用。" },
  high: { name: "高", about: "多想几种做法再选。适合牵涉多个文件的改动。" },
  xhigh: { name: "极高", about: "想得很久，会反复检查。适合查不出原因的问题。" },
  max: { name: "最高", about: "不赶时间时用，花费明显更多。" },
  ultra: { name: "超强", about: "最高的一档，最慢也最贵。" },
};

export const TIER_TEXT: Record<Tier, { name: string; about: string }> = {
  fast: { name: "快速", about: "问答和小改动" },
  balanced: { name: "均衡", about: "大多数事情用这个" },
  deep: { name: "深入", about: "难的、牵涉多的，会慢一些" },
};

/** A model with how much it thinks. `source` is the coding agent it belongs to, or `BOT_SOURCE`. */
export interface ModelValue {
  source: string;
  model: string;
  effort: Effort | null;
}

export interface ModelSource {
  id: string;
  label: string;
  /** Brand mark of the group's models; assistants' models have none. */
  icon?: string;
  /** What picking one of these does beyond changing the model. */
  note?: string;
  models: WorkerModel[];
}

/** The models of assistants, which the server calls itself; they belong to no coding agent. */
export const BOT_SOURCE = "bot";

/** The strongest effort the model takes that is not above `wanted`, else its weakest; null when it has none. */
export function fitEffort(model: WorkerModel | undefined, wanted: Effort | null | undefined): Effort | null {
  const efforts = model?.efforts ?? [];
  if (!efforts.length) return null;
  if (!wanted) return model!.default_effort ?? efforts[Math.floor((efforts.length - 1) / 2)]!;
  const limit = EFFORTS.indexOf(wanted);
  return [...efforts].reverse().find((e) => EFFORTS.indexOf(e) <= limit) ?? efforts[0]!;
}

export function findModel(sources: readonly ModelSource[], value: ModelValue | null): WorkerModel | undefined {
  return sources.find((s) => s.id === value?.source)?.models.find((m) => m.id === value?.model);
}

/** What a coding agent starts with when nothing was picked: its default, or its first model when the engine does not list that. */
export function workerDefault(worker: Worker | undefined): ModelValue | null {
  const model = worker?.models.find((m) => m.id === worker.default_model) ?? worker?.models[0];
  return model ? { source: worker!.id, model: model.id, effort: fitEffort(model, worker!.default_effort) } : null;
}

export function workerSources(workers: readonly Worker[]): ModelSource[] {
  return workers
    .filter((w) => w.enabled !== false && w.models.length > 0)
    .map((w) => ({ id: w.id, label: w.name, icon: w.icon ?? w.id, models: w.models }));
}

export function botSource(models: ModelsConfig | undefined, agent: Agent | undefined, note?: string): ModelSource {
  const ids = [...new Set([...(models?.models.map((m) => m.id) ?? []), ...(agent ? [agent.model] : [])])].filter(Boolean);
  return {
    id: BOT_SOURCE,
    label: agent ? `「${agent.name}」能用的` : "助手能用的",
    note,
    models: ids.map((id) => ({ id, name: id, description: "", efforts: [], default_effort: null, tier: null })),
  };
}

export function tierOf(tiers: readonly QuickTier[], value: ModelValue | null): QuickTier | undefined {
  return tiers.find((t) => t.worker === value?.source && t.model === value.model && (t.effort ?? null) === value.effort);
}

export function tierValue(t: QuickTier): ModelValue {
  return { source: t.worker, model: t.model, effort: t.effort ?? null };
}

/** `Opus 5.6 · 高`; the id when the engine no longer lists the model. */
export function modelLabel(sources: readonly ModelSource[], value: ModelValue | null): string {
  if (!value) return "默认模型";
  const name = findModel(sources, value)?.name ?? value.model;
  return value.effort ? `${name} · ${EFFORT_TEXT[value.effort].name}` : name;
}

/** The quick choices within one coding agent: the owner's where they name it, else its models by strength. */
export function tiersWithin(source: ModelSource | undefined, quick: readonly QuickTier[]): QuickTier[] {
  if (!source) return [];
  return (["fast", "balanced", "deep"] as const).flatMap((tier) => {
    const chosen = quick.find((q) => q.tier === tier && q.worker === source.id);
    if (chosen) return [chosen];
    const model = source.models.find((m) => m.tier === tier);
    return model ? [{ tier, worker: source.id, model: model.id, effort: fitEffort(model, null), custom: false }] : [];
  });
}
