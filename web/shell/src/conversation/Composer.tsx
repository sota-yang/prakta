import { useEffect, useRef, useState, type ReactNode } from "react";
import { useSkills } from "../api/queries";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { useStartAction } from "../plugins/useStartAction";
import { IconButton } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import type { MenuEntry } from "../ui/Menu";
import { useDraft } from "./drafts";
import { FilePicker } from "./FilePicker";

/**
 * Where something is said. What is typed is kept under `draft` while the owner
 * looks elsewhere, and comes back when it could not be sent.
 */
export function Composer({
  draft,
  label,
  onSend,
  onStop,
  left,
  model,
  botId,
  sessionId,
  files,
  rows = 1,
  autoFocus,
}: {
  draft: string;
  label: string;
  onSend: (text: string) => Promise<unknown>;
  /** Set while something runs: an empty box then stops it. */
  onStop?: () => void;
  left?: ReactNode;
  model?: ReactNode;
  /** The Bot spoken to, for the skills it has. */
  botId?: string;
  sessionId?: string;
  /** The branch whose files can be named. */
  files?: { projectId: string; branch: string } | null;
  rows?: number;
  autoFocus?: boolean;
}) {
  const shell = useShell();
  const [text, setText] = useDraft(shell.drafts, draft);
  const [sending, setSending] = useState(false);
  const [picking, setPicking] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const skills = useSkills().data?.items;
  const { actions, start } = useStartAction();
  const mine = botId ? (skills ?? []).filter((s) => s.used_by.includes(botId)) : [];
  const own = botId || sessionId ? (actions ?? []).filter((a) => a.by.includes("owner")) : [];

  useEffect(() => {
    if (autoFocus) box.current?.focus({ preventScroll: true });
  }, [autoFocus]);

  const insert = (piece: string) => {
    const now = shell.drafts.get(draft);
    setText(now && !/\s$/.test(now) ? `${now} ${piece}` : now + piece);
    box.current?.focus();
  };
  const send = async () => {
    const said = text.trim();
    if (!said || sending) return;
    setSending(true);
    setText("");
    try {
      await onSend(said);
    } catch (error) {
      if (!shell.drafts.get(draft)) setText(said);
      shell.failed(error, "没发出去，请重试");
    } finally {
      setSending(false);
    }
  };
  const add = (at: HTMLElement) => {
    const entries: MenuEntry[] = [
      files && { label: "提到一个项目文件", icon: <Icon name="doc" />, run: () => setPicking(true) },
      ...(mine.length ? [{ heading: "用一个技能" }] : []),
      ...mine.map((s) => ({
        label: s.title,
        detail: s.description?.split("\n")[0]?.slice(0, 60),
        icon: <Icon name="skill" />,
        run: () => insert(`用「${s.title}」技能：`),
      })),
      ...(own.length ? [{ heading: "插件能做的" }] : []),
      ...own.map((a) => ({
        label: a.title,
        icon: <PluginMark icon={a.icon} id={a.plugin_id} />,
        run: () => void start({ action: a.id }, sessionId),
      })),
    ];
    shell.menu(at, entries, mine.length + own.length > 9 ? { find: "搜技能和操作" } : {});
  };

  const stops = !!onStop && !text.trim();
  return (
    <div className="comp">
      <textarea
        ref={box}
        rows={rows}
        value={text}
        placeholder={label}
        aria-label={label}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing || e.keyCode === 229) return;
          e.preventDefault();
          void send();
        }}
      />
      <div className="cb">
        {files || mine.length || own.length ? (
          <IconButton icon="plus" label="加上文件、技能或插件的操作" aria-haspopup="menu" onClick={(e) => add(e.currentTarget)} />
        ) : null}
        {left}
        {model}
        <span className="sp" />
        {stops ? (
          <button type="button" className="send" aria-label="停下" title="停下" onClick={onStop}>
            <Icon name="stop" />
          </button>
        ) : (
          <button type="button" className="send" aria-label="发送" title="发送" disabled={!text.trim() || sending} onClick={() => void send()}>
            {sending ? <span className="spin" /> : <Icon name="send" />}
          </button>
        )}
      </div>
      {picking && files ? <FilePicker {...files} onPick={(file) => insert(`@${file} `)} onClose={() => setPicking(false)} /> : null}
    </div>
  );
}
