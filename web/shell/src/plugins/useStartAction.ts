import { useCallback } from "react";
import { useActions, useRunAction } from "../api/plugins";
import type { ActionRun, ShapeButton } from "../api/types";
import { useShell } from "../frame/shell";
import { missingFields, type Field } from "../ui/fields";

/**
 * Runs a plugin's action for the owner: what the button does not say is asked
 * for first, and what came back is told. Null when it was cancelled or failed.
 */
export function useStartAction() {
  const shell = useShell();
  const actions = useActions().data?.items;
  const run = useRunAction().mutateAsync;
  const start = useCallback(
    async (button: ShapeButton, sessionId?: string): Promise<ActionRun | null> => {
      const action = actions?.find((a) => a.id === button.action);
      const fields = (action?.input ?? []) as unknown as Field[];
      let input = (button.input ?? {}) as Record<string, unknown>;
      if (missingFields(fields, input).length || (!button.input && fields.length)) {
        const filled = await shell.ask({ title: action!.title, fields, values: input, confirm: action!.title });
        if (!filled) return null;
        input = filled;
      }
      try {
        const done = await run({ actionId: button.action, input, sessionId });
        shell.toast(done.status === "failed" ? done.text || "没能做到" : done.text || `${done.title}：好了`);
        return done.status === "failed" ? null : done;
      } catch (error) {
        shell.failed(error);
        return null;
      }
    },
    [actions, run, shell],
  );
  return { actions, start };
}
