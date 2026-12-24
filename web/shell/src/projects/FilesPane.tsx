import { useState } from "react";
import { ApiError } from "../api/client";
import { useBranchFile, useBranchFilesTree, useSaveBranchFileContent } from "../api/queries";
import type { FileContent, FileTreeResponse, Project } from "../api/types";
import { FilePicker } from "../conversation/FilePicker";
import { PaneHead } from "../frame/Page";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { CodeEditor } from "../ui/CodeEditor";
import { Button, IconButton } from "../ui/controls";
import { EditableDoc } from "../ui/EditableDoc";
import { BranchPick } from "./BranchPick";

type Node = FileTreeResponse["tree"][number];

export function FilesPane({ project, branch, file }: { project: Project; branch: string; file?: string }) {
  const [finding, setFinding] = useState(false);
  const at = (to: string, where = branch) =>
    `${path("r", project.id, "files")}?${new URLSearchParams({ branch: where, ...(to ? { file: to } : {}) }).toString()}`;
  return (
    <>
      <PaneHead title={file ? file.split("/").pop() : "文件"} back={file ? () => go(at(""), { replace: true }) : undefined}>
        <IconButton icon="search" label="找文件" onClick={() => setFinding(true)} />
        <BranchPick project={project} branch={branch} onPick={(b) => go(at(file ?? "", b), { replace: true })} />
      </PaneHead>
      {file ? <FileView key={`${branch}:${file}`} projectId={project.id} branch={branch} file={file} /> : <Tree projectId={project.id} branch={branch} onOpen={(p) => go(at(p), { replace: true })} />}
      {finding ? <FilePicker projectId={project.id} branch={branch} onPick={(p) => go(at(p), { replace: true })} onClose={() => setFinding(false)} /> : null}
    </>
  );
}

function Tree({ projectId, branch, onOpen }: { projectId: string; branch: string; onOpen: (file: string) => void }) {
  const { data, isError } = useBranchFilesTree(projectId, branch);
  return (
    <div className="pb">
      {data ? (
        data.tree.length ? <Nodes nodes={data.tree} onOpen={onOpen} /> : <p className="none">里面还没有文件</p>
      ) : isError ? (
        <p className="none">读不到这些文件，那台机器可能没连上</p>
      ) : (
        <span className="spin" />
      )}
    </div>
  );
}

function Nodes({ nodes, onOpen }: { nodes: readonly Node[]; onOpen: (file: string) => void }) {
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const toggle = (name: string) => {
    const next = new Set(open);
    if (!next.delete(name)) next.add(name);
    setOpen(next);
  };
  return (
    <ul className="files">
      {nodes.map((n) =>
        n.type === "file" ? (
          <li key={n.name}>
            <button type="button" onClick={() => onOpen(n.path ?? n.name)}>
              <Icon name="doc" />
              <span className="el">{n.name}</span>
            </button>
          </li>
        ) : (
          <li key={n.name}>
            <button type="button" aria-expanded={open.has(n.name)} onClick={() => toggle(n.name)}>
              <Icon name="chev" />
              <span className="el">{n.name}</span>
            </button>
            {open.has(n.name) && n.children ? <Nodes nodes={n.children} onOpen={onOpen} /> : null}
          </li>
        ),
      )}
    </ul>
  );
}

function FileView({ projectId, branch, file }: { projectId: string; branch: string; file: string }) {
  const { data, isError } = useBranchFile(projectId, branch, file);
  if (!data) {
    return <div className="pb">{isError ? <p className="none">读不到这个文件，可能太大，或者不是文字</p> : <span className="spin" />}</div>;
  }
  return <OpenFile projectId={projectId} branch={branch} file={data} />;
}

/** A file to read and correct. What someone else wrote meanwhile is not lost without asking. */
function OpenFile({ projectId, branch, file }: { projectId: string; branch: string; file: FileContent }) {
  const shell = useShell();
  const save = useSaveBranchFileContent();
  // The version that was opened: a newer one read in the background must not make an old edit look current.
  const [base, setBase] = useState(file.sha256);
  const [typed, setTyped] = useState<string | null>(null);
  const store = async (content: string) => {
    const write = (force: boolean) =>
      save.mutateAsync({ project: projectId, branch, path: file.path, content, baseSha: base, force });
    try {
      await write(false);
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 409) throw error;
      const over = await shell.ask({
        title: "这个文件刚被别人改过",
        note: "你打开以后，Bot 或别的程序也改了它。存你的，会盖掉那些改动。",
        confirm: "存我的",
        danger: true,
      });
      if (!over) return false;
      await write(true);
    }
    shell.toast("存好了");
    setTyped(null);
    return true;
  };
  if (/\.(md|markdown|mdx)$/i.test(file.path)) {
    return <EditableDoc text={file.content} name={file.path} onEdit={() => setBase(file.sha256)} onSave={store} />;
  }
  const dirty = typed !== null && typed !== file.content;
  const submit = () => {
    if (dirty) void store(typed).catch((error: unknown) => shell.failed(error, "没存上，请重试"));
  };
  return (
    <>
      <div className="editor">
        <CodeEditor
          value={typed ?? file.content}
          language={file.language}
          path={file.path}
          ariaLabel={file.path}
          onSave={submit}
          onChange={(text) => {
            if (typed === null) setBase(file.sha256);
            setTyped(text);
          }}
        />
      </div>
      {dirty ? (
        <div className="pdock acts">
          <Button kind="pri" busy={save.isPending} onClick={submit}>
            存好
          </Button>
          <Button kind="quiet" onClick={() => setTyped(null)}>
            不改了
          </Button>
        </div>
      ) : null}
    </>
  );
}
