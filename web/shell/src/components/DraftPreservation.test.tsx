import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { useState } from "react";
import { Composer } from "./Composer";

function DraftHarness() {
  // Mirrors the app: drafts keyed by composer key, held in state at the shell.
  const [drafts, setDrafts] = useState<Record<string, string>>({ "s:main": "remember me" });
  const [key, setKey] = useState("s:main");
  return (
    <>
      <Composer
        value={drafts[key] ?? ""}
        onChange={(v) => setDrafts((d) => ({ ...d, [key]: v }))}
        onSend={() => setDrafts((d) => ({ ...d, [key]: "" }))}
        placeholder="说点什么"
      />
      <button type="button" onClick={() => setKey("s:other")}>
        switch
      </button>
      <button type="button" onClick={() => setKey("s:main")}>
        back
      </button>
    </>
  );
}

describe("draft preservation", () => {
  test("typed draft survives switching composers and returns", () => {
    render(<DraftHarness />);
    const ta = screen.getByPlaceholderText("说点什么") as HTMLTextAreaElement;
    expect(ta.value).toBe("remember me");
    fireEvent.change(ta, { target: { value: "half-written question" } });
    fireEvent.click(screen.getByRole("button", { name: "switch" }));
    // New composer mounts empty; the old draft lives in the map.
    expect((screen.getByPlaceholderText("说点什么") as HTMLTextAreaElement).value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "back" }));
    expect((screen.getByPlaceholderText("说点什么") as HTMLTextAreaElement).value).toBe(
      "half-written question",
    );
  });

  test("restores the draft when the send rejects", async () => {
    function H() {
      const [v, setV] = useState("");
      return (
        <Composer
          value={v}
          onChange={setV}
          onSend={async () => {
            throw new Error("500");
          }}
        />
      );
    }
    render(<H />);
    const ta = screen.getByRole("textbox") as HTMLTextAreaElement;
    fireEvent.change(ta, { target: { value: "will be restored" } });
    fireEvent.keyDown(ta, { key: "Enter" });
    await new Promise((r) => setTimeout(r, 0));
    expect(ta.value).toBe("will be restored");
  });

  test("send clears the draft and disables the button when empty", () => {
    const onSend = vi.fn();
    function H() {
      const [v, setV] = useState("");
      return <Composer value={v} onChange={setV} onSend={onSend} />;
    }
    render(<H />);
    const ta = screen.getByRole("textbox") as HTMLTextAreaElement;
    const send = screen.getByRole("button", { name: "发送" });
    expect(send).toBeDisabled();
    fireEvent.change(ta, { target: { value: "hello" } });
    expect(send).not.toBeDisabled();
    fireEvent.keyDown(ta, { key: "Enter" });
    expect(onSend).toHaveBeenCalledWith("hello");
    expect(ta.value).toBe("");
  });
});
