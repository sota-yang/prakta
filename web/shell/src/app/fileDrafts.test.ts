import { describe, expect, test } from "vitest";
import { DraftStore } from "./drafts";
import { clearFileDraft, readFileBase, readFileDraft, writeFileDraft } from "./fileDrafts";

describe("file draft buffers", () => {
  test("an empty buffer is a real draft, not the absence of a draft", () => {
    const store = new DraftStore();
    const key = "wf:p:branch:empty.py";
    expect(readFileDraft(store, key)).toBeNull();

    writeFileDraft(store, key, "", "sha256");
    expect(readFileDraft(store, key)).toBe("");
    expect(readFileBase(store, key)).toBe("sha256");

    clearFileDraft(store, key);
    expect(readFileDraft(store, key)).toBeNull();
    expect(readFileBase(store, key)).toBeNull();
  });
});
