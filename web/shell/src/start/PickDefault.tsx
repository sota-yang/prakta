import { useState } from "react";
import { useGeneralSettings } from "../api/queries";
import { useSaveGeneral, useSetDefaultModel } from "../api/settings";
import type { ModelsConfig } from "../api/types";
import { Page } from "../frame/Page";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { hereZone } from "../settings/zones";
import { Button, SearchBox } from "../ui/controls";
import { Logo } from "../ui/marks";

/** The owner knows which of a relay's models is good; the list does not say. */
export function PickDefault({ config }: { config: ModelsConfig }) {
  const shell = useShell();
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState("");
  const setDefault = useSetDefaultModel();
  const zone = useGeneralSettings().data?.timezone;
  const saveGeneral = useSaveGeneral().mutate;
  const words = q.trim().toLowerCase();
  const shown = config.models.filter((m) => !words || `${m.title} ${m.id}`.toLowerCase().includes(words));
  const use = () => {
    // Days and quiet hours go by where the owner is, which the server cannot know.
    if (zone && zone !== hereZone()) saveGeneral({ timezone: hereZone() });
    setDefault.mutate({ model: picked }, { onSuccess: () => go("start"), onError: (error) => shell.failed(error, "没选成，请重试") });
  };
  return (
    <Page>
      <div className="page center first">
        <Logo size="xl" />
        <h1>接好了，先用哪个模型？</h1>
        <p className="lead">一共 {config.models.length} 个。以后随时能换，每个 Bot、每个任务也能单独选。</p>
        {config.models.length > 8 ? <SearchBox label="搜模型" value={q} onChange={setQ} /> : null}
        <div className="card pickers tall" role="radiogroup" aria-label="先用哪个模型">
          {shown.map((m) => (
            <button key={m.id} type="button" className="line tr" role="radio" aria-checked={m.id === picked} onClick={() => setPicked(m.id)}>
              <span className="x el mono">{m.title}</span>
              <span className="rad" />
            </button>
          ))}
          {shown.length ? null : <p className="none pad">没有找到</p>}
        </div>
        <div className="acts mt c">
          <Button kind="pri" size="lg" disabled={!picked} busy={setDefault.isPending} onClick={use}>
            就用它
          </Button>
        </div>
      </div>
    </Page>
  );
}
