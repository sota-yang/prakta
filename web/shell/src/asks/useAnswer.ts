import { useCallback, useRef } from "react";
import { useAnswerAsk, useSaveAskDraft } from "../api/queries";
import type { Ask } from "../api/types";
import { useShell } from "../frame/shell";
import { leave } from "../ui/movement";

/** An option by its place in the question, or the owner's own words. */
export type Answer = { option: number } | { text: string };

/**
 * Answers a question and lets its card leave; the card comes back when the
 * answer did not go through. A draft reply is saved first, as it goes with the answer.
 */
export function useAnswer() {
  const shell = useShell();
  const answer = useAnswerAsk();
  const saveDraft = useSaveAskDraft().mutateAsync;
  const { mutateAsync } = answer;
  const busy = useRef(false);
  const give = useCallback(
    async (ask: Ask, how: Answer, { card, draft }: { card?: HTMLElement | null; draft?: string } = {}) => {
      if (busy.current) return;
      busy.current = true;
      const undo = leave(card);
      try {
        if (draft !== undefined && draft !== (ask.draft ?? "")) await saveDraft({ askId: ask.id, draft });
        await mutateAsync({ askId: ask.id, answer: "option" in how ? { option_index: how.option } : { text: how.text } });
      } catch (error) {
        undo();
        shell.failed(error, "没答上，请重试");
      } finally {
        busy.current = false;
      }
    },
    [mutateAsync, saveDraft, shell],
  );
  return { give, pending: answer.isPending };
}
