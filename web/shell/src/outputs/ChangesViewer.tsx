import { useMemo, useState } from "react";
import { useBranchDiff, useSession, useSessionEntries } from "../api/queries";
import type { Output } from "../api/types";
import { changeNotes } from "../conversation/changeNotes";
import { go, path } from "../frame/route";
import { MergeBar } from "../projects/MergeBar";
import { IconButton } from "../ui/controls";
import { changesOf } from "../ui/diff";
import { DiffFiles, type LineRef } from "../ui/DiffFiles";
import type { Notes } from "./notes";
import { NoteBox, type Spot } from "./NoteBox";

const placeOf = (ref: LineRef) => `${ref.path}:${ref.line}${ref.side === "old" ? "（原来的行）" : ""}`;

/** The code changes of one Worker: why each file changed, its lines, and what the owner says about them. */
export function ChangesViewer({ output, notes }: { output: Output; notes: Notes }) {
  const changes = output.changes!;
  const { project_id: projectId, branch, worker_session_id: workerId } = changes;
  const diff = useBranchDiff(projectId, branch);
  const worker = useSession(workerId).data;
  const said = useSessionEntries(workerId).data;
  const reasons = useMemo(() => changeNotes(said ?? []), [said]);
  const files = useMemo(() => (diff.data?.files ?? []).map(changesOf), [diff.data]);
  const [spot, setSpot] = useState<Spot | null>(null);
  const busy = worker?.status === "running" || worker?.status === "waiting";

  if (diff.isError) {
    return (
      <div className="pb">
        <p className="none">
          读不到这些改动，分支可能已经合并或删掉了。
          <button type="button" className="tx" onClick={() => void diff.refetch()}>
            再试一次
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
                const box = at.getBoundingClientRect();
                setSpot({ place: placeOf(ref), x: Math.max(box.left, 0) + 48, y: box.bottom });
              }}
              under={(ref) =>
                notes.list.map((n, i) =>
                  n.place === placeOf(ref) ? (
                    <div key={i} className="onl">
                      <span>{n.text}</span>
                      <IconButton small icon="close" label="删掉这条意见" onClick={() => notes.remove(i)} />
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
            <p className="none">现在没有改动</p>
          )
        ) : (
          <span className="spin" />
        )}
        {diff.data && files.length ? (
          <p className="hint mt">点一行就能写意见</p>
        ) : null}
      </div>
      {files.length ? (
        <div className="pdock">
          <MergeBar
            projectId={projectId}
            branch={branch}
            title={output.title}
            busy={busy}
            onSession={(id) => go(path("c", id))}
          />
        </div>
      ) : null}
      {spot ? <NoteBox spot={spot} onAdd={(text) => notes.add({ place: spot.place, text })} onClose={() => setSpot(null)} /> : null}
    </>
  );
}
