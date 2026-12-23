import { useBranchDiff, useProjectBranches } from "../api/queries";
import type { Branch, Project } from "../api/types";
import { PaneHead } from "../frame/Page";
import { go, path } from "../frame/route";
import { Icon } from "../icons";
import { changesOf } from "../ui/diff";
import { DiffFiles } from "../ui/DiffFiles";
import { Card } from "../ui/rows";
import { shortWhen } from "../ui/when";
import { MergeBar } from "./MergeBar";

/** Work not taken in yet: every branch, or the changes of one. */
export function BranchesPane({ project, branch }: { project: Project; branch?: string }) {
  const all = path("r", project.id, "branches");
  const branches = useProjectBranches(project.id).data?.items.filter((b) => b.name !== project.default_branch);
  if (branch) return <OneBranch project={project} name={branch} title={branches?.find((b) => b.name === branch)?.title ?? branch} back={() => go(all, { replace: true })} />;
  return (
    <>
      <PaneHead title="分支" />
      <div className="pb">
        <Card empty={branches ? "没有等着合并的改动" : ""}>
          {branches?.map((b) => (
            <button key={b.id} type="button" className="line tr" onClick={() => go(`${all}?branch=${encodeURIComponent(b.name)}`, { replace: true })}>
              <Icon name="branch" />
              <span className="x">
                <span className="el">{b.title || b.name}</span>
                <small className="el">{stateOf(b)}</small>
              </span>
              <span className="mut d">{b.last_active_at ? shortWhen(b.last_active_at) : ""}</span>
            </button>
          ))}
        </Card>
      </div>
    </>
  );
}

function stateOf(b: Branch): string {
  const parts = [b.title ? b.name : "", b.dirty ? "有没提交的改动" : "", b.ahead ? `多 ${b.ahead} 个提交` : "", b.behind ? `落后 ${b.behind} 个` : ""];
  return parts.filter(Boolean).join("，") || "没有改动";
}

function OneBranch({ project, name, title, back }: { project: Project; name: string; title: string; back: () => void }) {
  const diff = useBranchDiff(project.id, name);
  const files = (diff.data?.files ?? []).map(changesOf);
  return (
    <>
      <PaneHead title={title} back={back} />
      <div className="pb">
        {diff.data ? (
          files.length ? <DiffFiles files={files} /> : <p className="none">现在没有改动</p>
        ) : diff.isError ? (
          <p className="none">读不到这些改动，分支可能已经合并或删掉了</p>
        ) : (
          <span className="spin" />
        )}
      </div>
      <div className="pdock">
        <MergeBar projectId={project.id} branch={name} title={title} busy={false} onSession={(id) => go(path("c", id))} />
      </div>
    </>
  );
}
