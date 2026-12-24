import { useMemo } from "react";
import { useBranchDiff, useSessionEntries } from "../api/queries";
import type { Output } from "../api/types";
import { changeNotes } from "../conversation/changeNotes";
import { go, path } from "../frame/route";
import { MergeBar } from "../projects/MergeBar";
import { IconButton } from "../ui/controls";
import { changesOf } from "../ui/diff";
import { DiffFiles, type LineRef } from "../ui/DiffFiles";
import type { Notes } from "./notes";
import { useNoteBox } from "./useNoteBox";

const placeOf = (ref: LineRef) => `${ref.path}:${ref.line}${ref.side === "old" ? "（原行）" : ""}`;

/** The code changes of one Worker: why each file changed, its lines, and what the owner says about them. */
export function ChangesViewer({ output, notes }: { output: Output; notes: Notes }) {
  const changes = output.changes!;
  const { project_id: projectId, branch, worker_session_id: workerId } = changes;
  const diff = useBranchDiff(projectId, branch);
  const said = useSessionEntries(workerId).data;
  const reasons = useMemo(() => changeNotes(said ?? []), [said]);
  const files = useMemo(() => (diff.data?.files ?? []).map(changesOf), [diff.data]);
  const { point, box } = useNoteBox((spot, text) => notes.add({ place: spot.place, text }));

  // Once merged the branch is gone: what was read of it stays on screen.
  if (diff.isError && !diff.data) {
    return (
      <div className="pb">
        <p className="none">
          加载失败，分支可能已合并或删除
          <button type="button" className="tx" onClick={() => void diff.refetch()}>
            重试
          </button>
        </p>
      </div>
    );
  }
  return (
    <>
      <div className="pb">
        {diff.data ? (
          files.length ? (
            <DiffFiles
              key={output.id}
              files={files}
              notes={reasons}
              onLine={(ref, at) => {
                const line = at.getBoundingClientRect();
                point({ place: placeOf(ref), x: Math.max(line.left, 0) + 48, y: line.bottom });
              }}
              under={(ref) =>
                notes.list.map((n, i) =>
                  n.place === placeOf(ref) ? (
                    <div key={i} className="onl">
                      <span>{n.text}</span>
                      <IconButton small icon="close" label="删除批注" onClick={() => notes.remove(i)} />
                    </div>
                  ) : null,
                )
              }
              right={(file) =>
                file.gone ? null : (
                  <IconButton
                    small
                    icon="upright"
                    label={`打开 ${file.path}`}
                    onClick={() =>
                      go(`${path("r", projectId, "files")}?${new URLSearchParams({ branch, file: file.path }).toString()}`)
                    }
                  />
                )
              }
            />
          ) : (
            <p className="none">暂无变更</p>
          )
        ) : (
          <span className="spin" />
        )}
        {diff.data && files.length ? (
          <p className="hint mt">点击任意行添加批注</p>
        ) : null}
      </div>
      {files.length ? (
        <div className="pdock">
          <MergeBar
            projectId={projectId}
            branch={branch}
            title={output.title}
            onSession={(id) => go(path("c", id))}
          />
        </div>
      ) : null}
      {box()}
    </>
  );
}
