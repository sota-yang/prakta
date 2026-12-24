import { usePlugins } from "../api/queries";
import { Page } from "../frame/Page";
import { useShell } from "../frame/shell";
import { NewTaskBox } from "./NewTaskBox";

const SHOWN = 4;

/** Only the question what to do, with what connected services suggest. */
export function NewTaskPage() {
  const shell = useShell();
  const plugins = usePlugins().data?.items ?? [];
  const tries = plugins.filter((p) => p.enabled && !p.error).flatMap((p) => p.examples ?? []).slice(0, SHOWN);
  // Another example takes the place of one, but not of the owner's own words.
  const withTry = (typed: string, t: string) => (typed && !tries.includes(typed) ? `${typed}\n${t}` : t);
  return (
    <Page>
      <div className="page center">
        <h1>要做什么？</h1>
        <NewTaskBox label="说说要做什么" rows={2} autoFocus />
        {tries.length ? (
          <div className="tries">
            {tries.map((t) => (
              <button key={t} type="button" onClick={() => shell.drafts.set("new", withTry(shell.drafts.get("new").trimEnd(), t))}>
                {t}
              </button>
            ))}
          </div>
        ) : null}
      </div>
    </Page>
  );
}
