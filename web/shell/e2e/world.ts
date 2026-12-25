import type { Page } from "@playwright/test";

/** Every page of the recorded demo world (src/mock). */
export const PAGES = [
  "",
  "focus",
  "new",
  "tasks",
  "tasks/done",
  "tasks/running",
  "tasks/archived",
  "t/k-feedback",
  "t/k-feedback?open=all",
  "t/k-traffic",
  "t/k-quota",
  "t/k-quota?open=trace",
  "t/k-quota?open=w:wquota",
  "t/k-quota?open=o:changes-wquota",
  "bots",
  "bots/new",
  "b/main",
  "b/cs",
  "b/cs/soul",
  "b/cs/memory",
  "b/cs/tools",
  "b/cs/talk",
  "b/cs/talk/cs-group",
  "b/cs/auto",
  "b/cs/history",
  "projects",
  "r/relaydesk",
  "r/relaydesk/files",
  "plugins",
  "plugins/new",
  "plugins/github_prs",
  "skills/cs%3Arelaydesk-ops",
  "skills/cs%3Arelaydesk-ops/scripts%2Fusage.py",
  "set/me",
  "set/look",
  "set/model",
  "set/note",
  "set/machine",
  "set/usage",
  "set/about",
  "start",
];

/** What a person would see as broken, in words. */
export const faults = (page: Page) =>
  page.evaluate(() => {
    const out: string[] = [];
    const describe = (el: Element) => `${el.tagName.toLowerCase()}.${el.className} "${(el.textContent ?? "").trim().slice(0, 30)}"`;
    if (document.documentElement.scrollWidth > window.innerWidth) out.push(`the page is ${document.documentElement.scrollWidth} px wide`);
    for (const column of document.querySelectorAll("#main, #main .page, #main .thread, #panel, #side")) {
      if (column.clientWidth && column.scrollWidth > column.clientWidth + 1) out.push(`${describe(column)} is ${column.scrollWidth - column.clientWidth} px too wide`);
    }
    for (const control of document.querySelectorAll("button, a[href], input, textarea, select")) {
      if (!(control as HTMLElement).checkVisibility()) continue;
      const labels = (control as HTMLInputElement).labels;
      const name = control.getAttribute("aria-label") ?? control.getAttribute("title") ?? labels?.[0]?.textContent ?? (control.textContent || control.getAttribute("placeholder"));
      if (!name?.trim()) out.push(`${describe(control)} has no name: ${control.outerHTML.slice(0, 120)}`);
    }
    if (!document.querySelector("#main")?.textContent?.trim()) out.push("nothing is on it");
    return out;
  });
