/** For the chosen one in a row that scrolls sideways: `ref={chosen ? intoView : undefined}`. */
export const intoView = (el: HTMLElement | null) => el?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
