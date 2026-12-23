import { useModels } from "../api/queries";
import { Page } from "../frame/Page";
import { ConnectModels } from "./ConnectModels";
import { FirstQuestions } from "./FirstQuestions";
import { PickDefault } from "./PickDefault";

/** The way in: without a model there is nobody to talk to, so that comes first; then the Bot asks. */
export function StartPage() {
  const config = useModels().data;
  if (!config) return <Page>{null}</Page>;
  if (!config.models.length) return <ConnectModels />;
  if (!config.default_picked) return <PickDefault config={config} />;
  return <FirstQuestions />;
}

/** Whether the way in is not done yet. */
export function useNotStarted(): boolean {
  const config = useModels().data;
  return !!config && (!config.models.length || !config.default_picked);
}
