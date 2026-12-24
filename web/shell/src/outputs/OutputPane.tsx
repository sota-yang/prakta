import { useEffect, useRef, useState, type ReactNode } from "react";
import { useCommentOutput, useDeleteOutput, useOutput, useOutputText, useRenameOutput, useSaveOutput } from "../api/outputs";
import { ApiError } from "../api/client";
import { useMarketEntries } from "../api/queries";
import type { OutputDetail, OutputVersion } from "../api/types";
import { fromHere, go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { PaneHead } from "../frame/Page";
import { Icon } from "../icons";
import { Button, IconButton, Pick } from "../ui/controls";
import { CodeEditor } from "../ui/CodeEditor";
import { PluginMark } from "../ui/marks";
import { shortWhen } from "../ui/when";
import { ChangesViewer } from "./ChangesViewer";
import { useNotes, type Notes } from "./notes";
import { outputAbout, outputIcon } from "./OutputCard";
import { useNoteBox } from "./useNoteBox";
import { ImageViewer, OpenedViewer, PageViewer, TextViewer } from "./viewers";

const HINTS: Partial<Record<OutputDetail["kind"], string>> = {
  text: "选中文字添加批注",
  page: "开启批注后点击页面元素",
  image: "开启批注后点击图片",
  file: "开启批注后点击页面元素",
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
  const { point, box } = useNoteBox((spot, text) => notes.add({ place: spot.place, text, ...(spot.path ? { path: spot.path } : {}) }));

  if (!output) {
    return (
      <>
        <PaneHead title={isError ? "无法打开" : ""} back={back} />
        <div className="pb">{isError ? <p className="none">产物不存在</p> : <span className="spin" />}</div>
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
        <IconButton icon="full" label={full ? "还原" : "全屏"} on={full} onClick={() => onFull(!full)} />
      </PaneHead>
      {old ? <OldVersion output={output} version={version} onLatest={() => setPicked(null)} /> : null}
      {body}
      {canSay && !old ? (
        <NotesBar
          output={output}
          notes={notes}
          hint={`${changed ? `版本 ${output.version}，修改处以绿色标出。` : ""}${HINTS[as] ?? ""}`}
          marking={points ? marking : undefined}
          onMarking={setMarking}
        />
      ) : null}
      {box(!points)}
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
      title: "重命名",
      fields: [{ key: "title", title: "名称", type: "string", required: true }],
      values: { title: output.title },
      submit: ({ title }) => rename({ id: output.id, title: String(title).trim() }),
    });
  };
  const erase = async () => {
    const sure = await shell.ask({ title: `删除「${output.title}」？`, note: "所有版本将一并删除，无法恢复。", confirm: "删除", danger: true });
    if (!sure) return;
    try {
      await remove({ id: output.id });
      onGone?.();
    } catch (error) {
      shell.failed(error, "删除失败，请重试");
    }
  };
  return (
    <>
      {output.versions.length > 1 ? (
        <Pick
          label="版本"
          onOpen={(at) =>
            shell.menu(
              at,
              [...output.versions].reverse().map((v) => ({
                label: `版本 ${v.version}${v.version === output.version ? "，最新" : ""}`,
                detail: `${v.from_version ? `恢复自版本 ${v.from_version}，` : v.made_by.kind === "owner" ? "手动编辑，" : ""}${shortWhen(v.created_at)}`,
                on: v.version === shown.version,
                run: () => onPick(v.version),
              })),
            )
          }
        >
          版本 {shown.version}
        </Pick>
      ) : null}
      <IconButton
        icon="more"
        label={`「${output.title}」的更多操作`}
        aria-haspopup="menu"
        onClick={(e) =>
          shell.menu(e.currentTarget, [
            onEdit && { label: "编辑", icon: <Icon name="edit" />, run: onEdit },
            { label: "下载", icon: <Icon name="download" />, run: () => window.location.assign(download) },
            { label: "重命名", icon: <Icon name="doc" />, run: () => void renameIt() },
            "-",
            { label: "删除", icon: <Icon name="close" />, bad: true, run: () => void erase() },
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
      shell.toast(`已恢复版本 ${version.version}，保存为版本 ${now.version}`);
    } catch (error) {
      shell.failed(error, "恢复失败，请重试");
    }
  };
  return (
    <div className="wtop">
      <span className="x">版本 {version.version}</span>
      <Button busy={save.isPending} onClick={() => void restore()}>
        恢复此版本
      </Button>
      <Button kind="quiet" onClick={onLatest}>
        查看最新版本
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
      shell.toast("批注已提交");
    } catch (error) {
      shell.failed(error, "提交失败，请重试");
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
              <IconButton small icon="close" label="删除批注" onClick={() => notes.remove(i)} />
            </li>
          ))}
        </ol>
      ) : null}
      <div className="acts">
        {count ? (
          <Button kind="pri" busy={send.isPending} onClick={() => void go()}>
            提交 {count} 条批注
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
          title: "已有更新的版本",
          note: `当前编辑基于版本 ${version.version}。保存后成为最新版本，其他版本保留。`,
          confirm: "保存",
        });
        if (over) await write(latest.current);
        return over;
      }).then((saved) => saved && onDone());
    } catch (error) {
      shell.failed(error, "保存失败，请重试");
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
            保存为新版本
          </Button>
          <Button kind="quiet" onClick={onDone}>
            取消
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
          <span className="x">安装「{opener.name}」后可在此打开并批注</span>
          <Button onClick={() => go(fromHere(path("plugins", opener.id)))}>查看</Button>
        </div>
      ) : (
        <p className="hint">暂无可打开此类文件的插件</p>
      )}
    </div>
  );
}
