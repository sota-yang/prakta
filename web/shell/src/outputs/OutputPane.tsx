import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useCommentOutput, useDeleteOutput, useOutput, useOutputText, useRenameOutput, useSaveOutput } from "../api/outputs";
import { ApiError } from "../api/client";
import { useMarketEntries } from "../api/queries";
import type { OutputDetail, OutputVersion } from "../api/types";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { PaneHead } from "../frame/Page";
import { Icon } from "../icons";
import { Button, IconButton, Pick } from "../ui/controls";
import { CodeEditor } from "../ui/CodeEditor";
import { PluginMark } from "../ui/marks";
import { shortWhen } from "../ui/when";
import { ChangesViewer } from "./ChangesViewer";
import { NoteBox, type Spot } from "./NoteBox";
import { useNotes, type Notes } from "./notes";
import { outputAbout, outputIcon } from "./OutputCard";
import { ImageViewer, OpenedViewer, PageViewer, TextViewer } from "./viewers";

const HINTS: Partial<Record<OutputDetail["kind"], string>> = {
  text: "选中一段字，就能写意见",
  page: "打开批注，再点页面上的任意一块",
  image: "打开批注，再点图上的任意位置",
  file: "打开批注，再点这一页上的任意一块",
};

interface OutputPaneProps {
  outputId: string;
  back?: () => void;
  full: boolean;
  onFull: (on: boolean) => void;
  /** Its text is being corrected: it must stay open whatever else comes up. */
  onEdit?: () => void;
}

/** Something a task made: looked at, commented on and corrected here. */
export function OutputPane({ outputId, back, full, onFull, onEdit }: OutputPaneProps) {
  const { data: output, isError } = useOutput(outputId);
  const notes = useNotes(outputId);
  // Follows the newest version until an older one is picked.
  const [picked, setPicked] = useState<number | null>(null);
  const [marking, setMarking] = useState(false);
  // The version the correction starts from: a newer one that comes in meanwhile is not lost unasked.
  const [editing, setEditing] = useState<OutputVersion | null>(null);
  const [spot, setSpot] = useState<Spot | null>(null);
  const closeSpot = useCallback(() => setSpot(null), []);
  // What is being written about one place is finished first.
  const written = useRef(false);
  const onWriting = useCallback((on: boolean) => void (written.current = on), []);
  const point = useCallback((next: Spot) => {
    if (!written.current) setSpot(next);
  }, []);

  if (!output) {
    return (
      <>
        <PaneHead title={isError ? "找不到了" : ""} back={back} />
        <div className="pb">{isError ? <p className="none">它可能已经被删掉了</p> : <span className="spin" />}</div>
      </>
    );
  }
  const version = output.versions.find((v) => v.version === picked) ?? output.versions.find((v) => v.version === output.version);
  const old = !!version && version.version !== output.version;
  const before = version && output.versions.find((v) => v.version === version.version - 1);
  // A plugin for this kind of file goes before what Prakta shows by itself.
  const as = output.kind !== "changes" && output.opener ? "file" : (version?.kind ?? output.kind);
  const shared = { title: output.title, notes: old ? [] : notes.list, marking: marking && !old, onSpot: point };

  let body: ReactNode;
  let points = false;
  if (output.kind === "changes") {
    body = <ChangesViewer output={output} notes={notes} />;
  } else if (!version) {
    body = null;
  } else if (editing) {
    body = <TextEditor output={output} version={editing} onDone={() => setEditing(null)} />;
  } else if (as === "text") {
    body = <TextViewer {...shared} outputId={output.id} version={version} before={before?.kind === "text" ? before : undefined} />;
  } else if (as === "page") {
    points = true;
    body = <PageViewer {...shared} url={version.url} />;
  } else if (as === "image") {
    points = true;
    body = <ImageViewer {...shared} url={version.url} />;
  } else if (output.opener) {
    points = true;
    body = <OpenedViewer {...shared} outputId={output.id} version={version.version} />;
  } else {
    body = <NoViewer output={output} />;
  }
  const canSay = output.kind === "changes" ? notes.list.length > 0 : !!version && !editing && (as !== "file" || !!output.opener);
  const changed = as === "text" && before?.kind === "text" && !notes.list.length;

  return (
    <>
      <PaneHead title={output.title} back={back}>
        <OutputTools
          output={output}
          shown={version}
          onPick={(v) => {
            setPicked(v === output.version ? null : v);
            setEditing(null);
          }}
          onEdit={
            version?.kind === "text" && !old && !editing
              ? () => {
                  setEditing(version);
                  onEdit?.();
                }
              : undefined
          }
          onGone={back}
        />
        <IconButton icon="full" label={full ? "缩回右边" : "放大"} on={full} onClick={() => onFull(!full)} />
      </PaneHead>
      {old ? <OldVersion output={output} version={version} onLatest={() => setPicked(null)} /> : null}
      {body}
      {canSay && !old ? (
        <NotesBar
          output={output}
          notes={notes}
          hint={`${changed ? `第 ${output.version} 版，改过的地方标了绿色。` : ""}${HINTS[as] ?? ""}`}
          marking={points ? marking : undefined}
          onMarking={setMarking}
        />
      ) : null}
      {spot ? (
        <NoteBox
          // Another place is another note.
          key={`${spot.path ?? ""}\n${spot.place}\n${spot.x},${spot.y}`}
          spot={spot}
          asking={!points}
          onWriting={onWriting}
          onAdd={(text) => notes.add({ place: spot.place, text, ...(spot.path ? { path: spot.path } : {}) })}
          onClose={closeSpot}
        />
      ) : null}
    </>
  );
}

function OutputTools({
  output,
  shown,
  onPick,
  onEdit,
  onGone,
}: {
  output: OutputDetail;
  shown: OutputVersion | undefined;
  onPick: (version: number) => void;
  onEdit?: () => void;
  onGone?: () => void;
}) {
  const shell = useShell();
  const rename = useRenameOutput().mutateAsync;
  const remove = useDeleteOutput().mutateAsync;
  if (output.kind === "changes" || !shown) return null;
  const download = `/api/outputs/${encodeURIComponent(output.id)}/download?version=${shown.version}`;
  const renameIt = async () => {
    await shell.ask({
      title: "改名",
      fields: [{ key: "title", title: "名字", type: "string", required: true }],
      values: { title: output.title },
      submit: ({ title }) => rename({ id: output.id, title: String(title).trim() }),
    });
  };
  const erase = async () => {
    const sure = await shell.ask({ title: `删掉「${output.title}」？`, note: "每一版都会删掉，找不回来。", confirm: "删掉", danger: true });
    if (!sure) return;
    try {
      await remove({ id: output.id });
      onGone?.();
    } catch (error) {
      shell.failed(error, "没能删掉，请重试");
    }
  };
  return (
    <>
      {output.versions.length > 1 ? (
        <Pick
          label="看哪一版"
          onOpen={(at) =>
            shell.menu(
              at,
              [...output.versions].reverse().map((v) => ({
                label: `第 ${v.version} 版${v.version === output.version ? "，最新" : ""}`,
                detail: `${v.from_version ? `退回第 ${v.from_version} 版，` : v.made_by.kind === "owner" ? "你改的，" : ""}${shortWhen(v.created_at)}`,
                on: v.version === shown.version,
                run: () => onPick(v.version),
              })),
            )
          }
        >
          第 {shown.version} 版
        </Pick>
      ) : null}
      <IconButton
        icon="more"
        label={`「${output.title}」的更多操作`}
        aria-haspopup="menu"
        onClick={(e) =>
          shell.menu(e.currentTarget, [
            onEdit && { label: "直接改字", icon: <Icon name="edit" />, run: onEdit },
            { label: "下载", icon: <Icon name="download" />, run: () => window.location.assign(download) },
            { label: "改名", icon: <Icon name="doc" />, run: () => void renameIt() },
            "-",
            { label: "删掉", icon: <Icon name="close" />, bad: true, run: () => void erase() },
          ])
        }
      />
    </>
  );
}

function OldVersion({ output, version, onLatest }: { output: OutputDetail; version: OutputVersion; onLatest: () => void }) {
  const shell = useShell();
  const save = useSaveOutput();
  const restore = async () => {
    try {
      const now = await save.mutateAsync({ id: output.id, restore: version.version });
      onLatest();
      shell.toast(`退回第 ${version.version} 版的内容，存成了第 ${now.version} 版`);
    } catch (error) {
      shell.failed(error, "没能退回，请重试");
    }
  };
  return (
    <div className="wtop">
      <span className="x">你在看第 {version.version} 版</span>
      <Button busy={save.isPending} onClick={() => void restore()}>
        退回这一版
      </Button>
      <Button kind="quiet" onClick={onLatest}>
        看最新的
      </Button>
    </div>
  );
}

/** What was said about it, sent to the Bot all at once. */
function NotesBar({
  output,
  notes,
  hint,
  marking,
  onMarking,
}: {
  output: OutputDetail;
  notes: Notes;
  hint: string;
  /** Undefined where nothing has to be switched on to point. */
  marking?: boolean;
  onMarking: (on: boolean) => void;
}) {
  const shell = useShell();
  const send = useCommentOutput();
  const count = notes.list.length;
  const mark =
    marking === undefined ? null : (
      <Button icon="edit" on={marking} onClick={() => onMarking(!marking)}>
        批注
      </Button>
    );
  const go = async () => {
    try {
      await send.mutateAsync({
        id: output.id,
        ...(output.kind === "changes" ? {} : { version: output.version }),
        comments: [...notes.list],
      });
      notes.clear();
      onMarking(false);
      shell.toast("发给它了，改好会有新的一版");
    } catch (error) {
      shell.failed(error, "没发出去，请重试");
    }
  };
  return (
    <div className="nbar">
      {count ? (
        <ol>
          {notes.list.map((n, i) => (
            <li key={i}>
              <span className="x">
                <small className="el">{n.place}</small>
                <span>{n.text}</span>
              </span>
              <IconButton small icon="close" label="删掉这条意见" onClick={() => notes.remove(i)} />
            </li>
          ))}
        </ol>
      ) : null}
      <div className="acts">
        {count ? (
          <Button kind="pri" busy={send.isPending} onClick={() => void go()}>
            让它改这 {count} 处
          </Button>
        ) : null}
        {mark ?? (count ? null : <Icon name="edit" />)}
        {count ? null : <span className="hint">{hint}</span>}
      </div>
    </div>
  );
}

function TextEditor({ output, version, onDone }: { output: OutputDetail; version: OutputVersion; onDone: () => void }) {
  const shell = useShell();
  const text = useOutputText(output.id, version.version, version.url).data;
  const save = useSaveOutput();
  const [typed, setTyped] = useState<string | null>(null);
  const latest = useRef(output.version);
  useEffect(() => {
    latest.current = output.version;
  }, [output.version]);
  const keep = async () => {
    if (typed === null || typed === text) return onDone();
    const write = (base: number) => save.mutateAsync({ id: output.id, text: typed, base });
    try {
      await write(version.version).catch(async (error: unknown) => {
        if (!(error instanceof ApiError) || error.status !== 409) throw error;
        const over = await shell.ask({
          title: "它刚刚有了新的一版",
          note: `你改的是第 ${version.version} 版。存你的，会成为最新的一版；那一版也留着，随时能退回去。`,
          confirm: "存我的",
        });
        if (over) await write(latest.current);
        return over;
      }).then((saved) => saved && onDone());
    } catch (error) {
      shell.failed(error, "没存上，请重试");
    }
  };
  if (text === undefined) return <div className="pb">{<span className="spin" />}</div>;
  return (
    <>
      <div className="editor">
        <CodeEditor value={typed ?? text} path={version.name} onChange={setTyped} />
      </div>
      <div className="nbar">
        <div className="acts">
          <Button kind="pri" busy={save.isPending} onClick={() => void keep()}>
            存成新的一版
          </Button>
          <Button kind="quiet" onClick={onDone}>
            不改了
          </Button>
        </div>
      </div>
    </>
  );
}

/** A kind of file nothing here can show: get it, or the plugin that opens it. */
function NoViewer({ output }: { output: OutputDetail }) {
  const market = useMarketEntries().data?.items;
  const ext = output.name.includes(".") ? output.name.split(".").pop()!.toLowerCase() : "";
  const opener = ext ? market?.find((m) => !m.installed && m.opens?.includes(ext)) : undefined;
  return (
    <div className="pb nofile">
      <span className="oi big">
        <Icon name={outputIcon(output)} />
      </span>
      <h2>{output.name}</h2>
      <p>{outputAbout(output)}</p>
      <div className="acts">
        <a className="btn pri" href={`/api/outputs/${encodeURIComponent(output.id)}/download`} download>
          下载
        </a>
      </div>
      {opener ? (
        <div className="hintbox">
          <PluginMark icon={opener.icon} id={opener.id} size="l" />
          <span className="x">装上「{opener.name}」就能在这里打开，也能写意见</span>
          <Button onClick={() => go(path("plugins", opener.id))}>去看看</Button>
        </div>
      ) : (
        <p className="hint">这种文件还没有插件能打开。要改哪里，在中间跟 Bot 说。</p>
      )}
    </div>
  );
}
