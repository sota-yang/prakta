import { useCallback, useRef } from "react";
import { useAnswerAsk, useSaveAskDraft } from "../api/queries";
import type { Ask } from "../api/types";
import { useShell } from "../frame/shell";
import { leave } from "../ui/movement";

/** An option by its place in the question, or the owner's own words. */
export type Answer = { option: number } | { text: string };

interface With {
  card?: HTMLElement | null;
  draft?: string;
}

/**
 * Answers a question and lets its card leave; the card comes back when the
 * answer did not go through. A draft reply is saved first, as it goes with the
 * answer. `give` rejects then, for whoever keeps the words; `choose` says it.
 */
export function useAnswer() {
  const shell = useShell();
  const answer = useAnswerAsk();
  const saveDraft = useSaveAskDraft().mutateAsync;
  const { mutateAsync } = answer;
  const busy = useRef(false);
  const give = useCallback(
    async (ask: Ask, how: Answer, { card, draft }: With = {}) => {
      if (busy.current) throw new Error("上一句还在路上，等一下再发");
      busy.current = true;
      const undo = leave(card);
      try {
        if (draft !== undefined && draft !== (ask.draft ?? "")) await saveDraft({ askId: ask.id, draft });
        await mutateAsync({ askId: ask.id, answer: "option" in how ? { option_index: how.option } : { text: how.text } });
      } catch (error) {
        undo();
        throw error;
      } finally {
        busy.current = false;
      }
    },
    [mutateAsync, saveDraft],
  );
  const choose = useCallback(
    (ask: Ask, how: Answer, rest?: With) => {
      if (!busy.current) void give(ask, how, rest).catch((error: unknown) => shell.failed(error, "没答上，请重试"));
    },
    [give, shell],
  );
  return { give, choose, pending: answer.isPending };
}
