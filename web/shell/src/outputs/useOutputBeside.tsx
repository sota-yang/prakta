import { useCallback, useState } from "react";
import type { PaneSpec } from "../frame/Page";
import { setParam, useRoute } from "../frame/route";
import { useShell } from "../frame/shell";
import { OutputPane } from "./OutputPane";

/** The output the address opens beside a conversation, and how to open one. */
export function useOutputBeside(): { pane: PaneSpec | null; show: (outputId: string) => void } {
  const setPane = useShell().pane.set;
  const open = useRoute().params.get("open") ?? "";
  const [full, setFull] = useState(false);
  const show = useCallback(
    (id: string) => {
      // First, so that where it is a step of its own, that step has the new address.
      setPane(true);
      setParam("open", `o:${id}`);
    },
    [setPane],
  );
  const id = open.startsWith("o:") ? open.slice(2) : "";
  const back = () => setParam("open", null);
  const pane = id ? { id: open, wide: true, full, body: <OutputPane key={id} outputId={id} back={back} full={full} onFull={setFull} /> } : null;
  return { pane, show };
}
