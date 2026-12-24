import { usePlugins } from "../api/queries";
import { addExample } from "../conversation/drafts";
import { Page } from "../frame/Page";
import { useShell } from "../frame/shell";
import { NewTaskBox } from "./NewTaskBox";

const SHOWN = 4;

/** Only the question what to do, with what connected services suggest. */
export function NewTaskPage() {
  const shell = useShell();
  const plugins = usePlugins().data?.items ?? [];
  const tries = plugins.filter((p) => p.enabled && !p.error).flatMap((p) => p.examples ?? []).slice(0, SHOWN);
  return (
    <Page>
      <div className="page center">
        <h1>新任务</h1>
        <NewTaskBox label="描述任务" rows={2} autoFocus />
        {tries.length ? (
          <div className="tries">
            {tries.map((t) => (
              <button key={t} type="button" onClick={() => addExample(shell.drafts, "new", t, tries)}>
                {t}
              </button>
            ))}
          </div>
        ) : null}
      </div>
    </Page>
  );
}
