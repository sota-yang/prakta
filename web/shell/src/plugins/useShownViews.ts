import { useCallback, useMemo } from "react";
import { useViews } from "../api/plugins";
import { useAppearanceSettings, useSaveAppearance } from "../api/queries";
import type { ViewDescriptor } from "../api/types";

export type ViewPlace = ViewDescriptor["places"][number];

/** Which plugin views are shown where: all a plugin offers, less what the owner took away. */
export function useShownViews() {
  const views = useViews().data?.items;
  const appearance = useAppearanceSettings().data;
  const save = useSaveAppearance().mutate;
  const hidden = useMemo(() => new Set(appearance?.hidden_views ?? []), [appearance]);

  const shown = useCallback((view: string, place: ViewPlace) => !hidden.has(`${view}@${place}`), [hidden]);
  const at = useCallback(
    (place: ViewPlace) => (views ?? []).filter((v) => v.places.includes(place) && shown(v.id, place)),
    [shown, views],
  );
  const show = useCallback(
    (view: string, place: ViewPlace, on: boolean) => {
      const key = `${view}@${place}`;
      const rest = [...hidden].filter((k) => k !== key);
      save({ hidden_views: on ? rest : [...rest, key] });
    },
    [hidden, save],
  );
  return { views, at, shown, show };
}
