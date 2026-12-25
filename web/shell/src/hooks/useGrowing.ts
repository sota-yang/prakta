import { useLayoutEffect, type RefObject } from "react";

/** Makes a text box as high as its text where the browser does not (`field-sizing`, Safari before 26). */
export function useGrowing(ref: RefObject<HTMLTextAreaElement | null>, text: string) {
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box || typeof CSS === "undefined" || CSS.supports("field-sizing", "content")) return;
    box.style.height = "auto";
    if (text) box.style.height = `${box.scrollHeight}px`;
  }, [ref, text]);
}
