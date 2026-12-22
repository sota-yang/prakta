import { useState } from "react";
import { Icon } from "../icons";
import type { ActorRef } from "../api/types";
import { Aic } from "./Avatar";
import { Composer } from "./Composer";
import { Picker } from "./controls";

export type Effort = "low" | "medium" | "high";

export const EFFORT_LABEL: Record<Effort, string> = { low: "低", medium: "中", high: "高" };

export interface NewSelection {
  /** Agent id or worker id. */
  who: string;
  project: string | null;
  /** An existing branch; null = a new one. */
  branch: string | null;
  /** The new branch's name; empty lets the server name it. */
  newBranch: string;
  model: string | null;
  effort: Effort | null;
  readOnly: boolean;
}

/** The 新建对话 view (`.newv`): prompt + who / project / branch / model / effort pickers. */
export function NewView({
  selection,
  who,
  model,
  defaultEffort,
  hasEffort,
  machineTag,
  whereRef,
  onPickWho,
  onPickWhere,
  onPickBranch,
  onNewBranch,
  onPickModel,
  onPickEffort,
  onToggleReadOnly,
  onSubmit,
  text: textProp,
  onTextChange,
  heading = "新建对话",
  placeholder = "输入要做的事，例如：在额度页加一行，显示下次重置时间",
}: {
  selection: NewSelection;
  who: ActorRef | undefined;
  /** The model the worker will start with; null hides the picker (the engine lists none). */
  model?: string | null;
  defaultEffort?: Effort | null;
  hasEffort?: boolean;
  /** Machine name when the chosen project is not on the main machine. */
  machineTag?: string;
  whereRef?: React.Ref<HTMLButtonElement>;
  onPickWho?: (el: HTMLElement) => void;
  onPickWhere?: (el: HTMLElement) => void;
  onPickBranch?: (el: HTMLElement) => void;
  onNewBranch?: (name: string) => void;
  /** Absent when the worker offers no model to pick: the model shows, not as a menu. */
  onPickModel?: (el: HTMLElement) => void;
  onPickEffort?: (el: HTMLElement) => void;
  onToggleReadOnly?: () => void;
  /** Return false / a rejecting promise to keep the draft after a failed start. */
  onSubmit?: (text: string) => void | boolean | Promise<void | boolean>;
  /** Controlled draft text (persisted by the parent across tab switches). */
  text?: string;
  onTextChange?: (value: string) => void;
  heading?: string;
  placeholder?: string;
}) {
  const [innerText, setInnerText] = useState("");
  const controlled = textProp !== undefined;
  const text = controlled ? textProp : innerText;
  const setText = (next: string) => {
    if (!controlled) setInnerText(next);
    onTextChange?.(next);
  };
  const isWorker = who?.kind === "worker";
  const effort = selection.effort ?? defaultEffort;

  return (
    <div className="newv">
      <h1>{heading}</h1>
      <Composer
        value={text}
        onChange={setText}
        rows={3}
        placeholder={placeholder}
        onSend={async (t) => {
          const ok = await onSubmit?.(t);
          if (ok !== false) setText("");
          return ok;
        }}
        left={
          <>
            {onPickWho ? (
              <Picker selected onClick={(e) => onPickWho(e.currentTarget)}>
                {who ? <Aic actor={who} size="sm" /> : null}
                {who?.name}
              </Picker>
            ) : (
              <span className="pick sel static">
                {who ? <Aic actor={who} size="sm" /> : null}
                {who?.name}
              </span>
            )}
            {isWorker ? (
              <Picker ref={whereRef} selected={!!selection.project} onClick={(e) => onPickWhere?.(e.currentTarget)}>
                <Icon name="folder" />
                <span className={selection.project ? "mono" : undefined}>{selection.project ?? "选择项目"}</span>
                {machineTag ? <span className="mtag">{machineTag}</span> : null}
              </Picker>
            ) : null}
            {isWorker && selection.project ? (
              <Picker selected aria-label="分支" onClick={(e) => onPickBranch?.(e.currentTarget)}>
                <Icon name="branch" />
                <span className={selection.branch ? "mono" : undefined}>{selection.branch ?? "新分支"}</span>
              </Picker>
            ) : null}
            {isWorker && selection.project && !selection.branch ? (
              <input
                className="brname mono"
                aria-label="新分支的名字"
                placeholder="分支名（留空自动生成）"
                spellCheck={false}
                autoComplete="off"
                value={selection.newBranch}
                onChange={(e) => onNewBranch?.(e.target.value)}
              />
            ) : null}
            {isWorker && model ? (
              <Picker
                aria-label="模型"
                disabled={!onPickModel}
                title={onPickModel ? undefined : "该 Agent 未提供其他模型"}
                onClick={(e) => onPickModel?.(e.currentTarget)}
              >
                <span className="mono">{model}</span>
              </Picker>
            ) : null}
            {isWorker && hasEffort ? (
              <Picker onClick={(e) => onPickEffort?.(e.currentTarget)}>
                强度 {effort ? EFFORT_LABEL[effort] : "高"}
              </Picker>
            ) : null}
            {isWorker ? (
              <button
                type="button"
                className={`pick rotog${selection.readOnly ? " sel on" : ""}`}
                aria-pressed={selection.readOnly}
                title="只读：只阅读代码和给出意见，不修改文件"
                onClick={onToggleReadOnly}
              >
                <Icon name="eye" />
                只读
              </button>
            ) : null}
          </>
        }
      />
    </div>
  );
}
