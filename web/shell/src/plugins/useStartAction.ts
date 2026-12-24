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
      const input = (button.input ?? {}) as Record<string, unknown>;
      const execute = async (input: Record<string, unknown>) => {
        const done = await run({ actionId: button.action, input, sessionId });
        if (done.status === "failed") throw new Error(done.text || "操作失败");
        shell.toast(done.text || `${done.title}：已完成`);
        return done;
      };
      if (action && (missingFields(fields, input).length || (!button.input && fields.length))) {
        let done: ActionRun | null = null;
        await shell.ask({
          title: action.title,
          fields,
          values: input,
          confirm: action.title,
          slow: true,
          submit: async (filled) => {
            done = await execute(filled);
          },
        });
        return done;
      }
      try {
        return await execute(input);
      } catch (error) {
        shell.failed(error);
        return null;
      }
    },
    [actions, run, shell],
  );
  return { actions, start };
}
