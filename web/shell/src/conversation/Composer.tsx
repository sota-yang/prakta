import { useEffect, useRef, useState, type ReactNode } from "react";
import { useSkills } from "../api/queries";
import type { SessionEntry } from "../api/types";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { useStartAction } from "../plugins/useStartAction";
import { cx, IconButton } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import type { MenuEntry } from "../ui/Menu";
import { useDraft } from "./drafts";
import { FilePicker } from "./FilePicker";
import { Pictures } from "./Pictures";
import { PICTURE_TYPES, picturesIn, usePictures, withPictures } from "./usePictures";
import { useGrowing } from "../hooks/useGrowing";

export type Shown = Pick<SessionEntry, "text" | "pictures">;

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
  picturesFor = sessionId,
  files,
  rows = 1,
  autoFocus,
}: {
  draft: string;
  label: string;
  /** `text` names the pictures that go along; `shown` is how it will be read. */
  onSend: (text: string, shown: Shown) => Promise<unknown>;
  /** Set while something runs: an empty box then stops it. */
  onStop?: () => void;
  left?: ReactNode;
  model?: ReactNode;
  /** The Bot spoken to, for the skills it has. */
  botId?: string;
  sessionId?: string;
  /** The session that gets the pictures, once there is one; null where none can be sent. */
  picturesFor?: string | null;
  /** The branch whose files can be named. */
  files?: { projectId: string; branch: string } | null;
  rows?: number;
  autoFocus?: boolean;
}) {
  const shell = useShell();
  const [text, setText] = useDraft(shell.drafts, draft);
  const [sending, setSending] = useState(false);
  const [picking, setPicking] = useState(false);
  const [over, setOver] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const chooser = useRef<HTMLInputElement>(null);
  const takes = picturesFor !== null;
  const sent = usePictures(draft, picturesFor ?? undefined);
  const pictures = takes ? sent.pictures : [];
  const uploading = takes && sent.coming.length > 0;
  useGrowing(box, text);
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
  const add = (given: File[]) => (takes ? void sent.add(given) : shell.toast("此处不能发送图片"));
  // What was pressed is gone; on a phone the keyboard would come up.
  const back = () => (shell.touch ? undefined : box.current?.focus());
  const empty = !text.trim() && !pictures.length;
  const send = async () => {
    const said = text.trim();
    if (empty || sending || uploading) return;
    setSending(true);
    setText("");
    if (pictures.length) sent.change(() => []);
    try {
      await onSend(withPictures(said, pictures), {
        text: said,
        ...(pictures.length ? { pictures: pictures.map(({ name, url }) => ({ name, url })) } : {}),
      });
    } catch (error) {
      if (!shell.drafts.get(draft)) setText(said);
      if (pictures.length) sent.change((now) => [...pictures, ...now]);
      shell.failed(error, "发送失败，请重试");
    } finally {
      setSending(false);
    }
  };
  const offer = (at: HTMLElement) => {
    const entries: MenuEntry[] = [
      takes && { label: "添加图片", icon: <Icon name="image" />, run: () => chooser.current?.click() },
      files && { label: "引用项目文件", icon: <Icon name="doc" />, run: () => setPicking(true) },
      ...(mine.length ? [{ heading: "技能" }] : []),
      ...mine.map((s) => ({
        label: s.title,
        detail: s.description?.split("\n")[0]?.slice(0, 60),
        icon: <Icon name="skill" />,
        run: () => insert(`使用「${s.title}」技能：`),
      })),
      ...(own.length ? [{ heading: "插件操作" }] : []),
      ...own.map((a) => ({
        label: a.title,
        icon: <PluginMark icon={a.icon} id={a.plugin_id} />,
        run: () => void start({ action: a.id }, sessionId),
      })),
    ];
    shell.menu(at, entries, mine.length + own.length > 9 ? { find: "搜索技能和操作" } : {});
  };

  const stops = !!onStop && empty && !uploading;
  return (
    <div
      className={cx("comp", over && "over")}
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={(e) => setOver(e.currentTarget.contains(e.relatedTarget as Node | null))}
      onDrop={(e) => {
        setOver(false);
        if (!e.dataTransfer.files.length) return;
        // Else the browser leaves the page to show the file.
        e.preventDefault();
        add([...e.dataTransfer.files]);
      }}
    >
      {takes ? (
        <Pictures
          pictures={pictures}
          coming={sent.coming}
          onRemove={(p) => {
            sent.change((now) => now.filter((q) => q.url !== p.url));
            back();
          }}
          onCancel={(id) => {
            sent.cancel(id);
            back();
          }}
        />
      ) : null}
      <textarea
        ref={box}
        rows={rows}
        value={text}
        placeholder={label}
        aria-label={label}
        onChange={(e) => setText(e.target.value)}
        onPaste={(e) => {
          const pasted = picturesIn(e.clipboardData);
          if (!pasted.length) return;
          e.preventDefault();
          add(pasted);
        }}
        onKeyDown={(e) => {
          // The keyboard of a phone has no Shift+Enter; there the button sends.
          if (shell.touch && Math.min(screen.width, screen.height) < 500) return;
          if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing || e.keyCode === 229) return;
          e.preventDefault();
          void send();
        }}
      />
      <div className="cb">
        {takes || files || mine.length || own.length ? (
          <IconButton icon="plus" label="添加文件、技能或操作" aria-haspopup="menu" onClick={(e) => offer(e.currentTarget)} />
        ) : null}
        <input
          ref={chooser}
          type="file"
          hidden
          multiple
          accept={PICTURE_TYPES}
          aria-label="选择图片"
          onChange={(e) => {
            add([...(e.target.files ?? [])]);
            // The same picture can be chosen again.
            e.target.value = "";
          }}
        />
        {left}
        {model}
        <span className="sp" />
        {stops ? (
          <button type="button" className="send" aria-label="停止" title="停止" onClick={onStop}>
            <Icon name="stop" />
          </button>
        ) : (
          <button type="button" className="send" aria-label="发送" title="发送" disabled={empty || sending || uploading} onClick={() => void send()}>
            {sending ? <span className="spin" /> : <Icon name="send" />}
          </button>
        )}
      </div>
      {picking && files ? <FilePicker {...files} onPick={(file) => insert(`@${file} `)} onClose={() => setPicking(false)} /> : null}
    </div>
  );
}
