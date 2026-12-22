import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import { EditorView } from "@codemirror/view";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

async function bootSkills() {
  const r = renderApp("#/set?page=skill");
  cleanup = r.cleanup;
  await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
  const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
  await within(main).findByText("relaydesk-ops");
  return main;
}

describe("skills settings route", () => {
  test("opens on the first skill that can be edited, unfolded", async () => {
    const main = await bootSkills();
    await waitFor(() => expect(main.querySelector(".skf .dh")?.textContent).toContain("skills/SKILL.md"));
    await waitFor(() => expect(main.querySelector(".skf .cm-content")?.getAttribute("contenteditable")).toBe("true"));
    expect(within(main).getAllByText("SKILL.md").length).toBeGreaterThan(0);
  });

  test("tree + markdown file; plugin skill is read-only", async () => {
    const main = await bootSkills();
    // Open the plugin skill lark-im, then its SKILL.md.
    fireEvent.click(within(main).getByText("lark-im"));
    const skillFile = await within(main).findAllByText("SKILL.md");
    // The last SKILL.md in the tree is lark-im's after expanding.
    fireEvent.click(skillFile[skillFile.length - 1]!);
    await waitFor(() => expect(main.textContent).toContain("看有哪些命令"));
    expect(within(main).getByText("只读")).toBeInTheDocument();
    expect(main.querySelector(".skf .cm-content")?.getAttribute("contenteditable")).toBe("false");
  });

  test("an editable code file opens in the editor and saves", async () => {
    const main = await bootSkills();
    // The first editable skill is open by default; unfold relaydesk-ops and open scripts/usage.py.
    fireEvent.click(within(main).getByText("relaydesk-ops"));
    const usage = await within(main).findByText("usage.py");
    fireEvent.click(usage);
    await waitFor(() => expect(main.textContent).toContain("import sys"));
    expect(within(main).queryByRole("button", { name: "预览" })).toBeNull();
    const view = EditorView.findFromDOM(main.querySelector<HTMLElement>(".skf .cm-editor")!)!;
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: "print('x')" } });
    fireEvent.click(await within(main).findByRole("button", { name: "保存" }));
    expect(await screen.findByText("已保存")).toBeInTheDocument();
  });
});
