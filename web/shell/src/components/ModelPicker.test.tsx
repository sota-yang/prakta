import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useRef, useState } from "react";
import { describe, expect, test } from "vitest";
import type { ModelSource, ModelValue } from "../app/modelChoice";
import { ModelPicker } from "./ModelPicker";

const SOURCES: ModelSource[] = [
  {
    id: "cc",
    label: "Claude Code",
    models: [
      { id: "opus", name: "Opus", description: "难的任务。", efforts: ["low", "high", "max"], default_effort: "high", tier: "deep" },
      { id: "haiku", name: "Haiku", description: "", efforts: ["low"], default_effort: "low", tier: "fast" },
    ],
  },
  { id: "bot", label: "助手能用的", models: [{ id: "flash", name: "flash", description: "", efforts: [], default_effort: null, tier: null }] },
];

function Harness() {
  const ref = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState<ModelValue | null>({ source: "cc", model: "opus", effort: "max" });
  return (
    <>
      <button ref={ref} type="button" onClick={() => setOpen(true)}>
        模型
      </button>
      <output>{`${value?.model} ${value?.effort}`}</output>
      {open ? <ModelPicker anchor={ref} sources={SOURCES} value={value} onChange={setValue} onClose={() => setOpen(false)} /> : null}
    </>
  );
}

async function open() {
  render(<Harness />);
  screen.getByRole("button", { name: "模型" }).focus();
  fireEvent.click(screen.getByRole("button", { name: "模型" }));
  return screen.findByRole("dialog", { name: "选择模型" });
}

describe("the model picker", () => {
  test("search narrows the models of every source and says when there is none", async () => {
    const picker = await open();
    const search = within(picker).getByRole("textbox", { name: "搜索模型" });
    expect(search).toHaveFocus();
    fireEvent.change(search, { target: { value: "FLA" } });
    expect(within(picker).queryByRole("group", { name: "Claude Code" })).toBeNull();
    expect(within(picker).getByRole("button", { name: "flash" })).toBeInTheDocument();
    fireEvent.change(search, { target: { value: "zzz" } });
    expect(within(picker).getByText("没有找到「zzz」")).toBeInTheDocument();
  });

  test("a model takes the nearest effort it has; one without efforts says so", async () => {
    const picker = await open();
    fireEvent.click(within(picker).getByRole("button", { name: "Haiku" }));
    expect(screen.getByRole("status")).toHaveTextContent("haiku low");
    fireEvent.click(within(picker).getByRole("button", { name: "flash" }));
    expect(screen.getByRole("status")).toHaveTextContent("flash null");
    expect(within(picker).queryByRole("radiogroup")).toBeNull();
    expect(within(picker).getByText("这个模型没有思考强度可调。")).toBeInTheDocument();
  });

  test("the arrows move through models and efforts; Escape closes and returns focus", async () => {
    const picker = await open();
    const search = within(picker).getByRole("textbox", { name: "搜索模型" });
    fireEvent.keyDown(search, { key: "ArrowDown" });
    expect(within(picker).getByRole("button", { name: "Opus" })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "ArrowUp" });
    expect(within(picker).getByRole("button", { name: "flash" })).toHaveFocus();
    const low = within(picker).getByRole("radio", { name: "低" });
    low.focus();
    fireEvent.keyDown(low, { key: "ArrowRight" });
    expect(within(picker).getByRole("radio", { name: "高" })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByRole("button", { name: "模型" })).toHaveFocus();
  });
});
