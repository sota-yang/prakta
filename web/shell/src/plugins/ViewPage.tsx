import { useViewData } from "../api/plugins";
import { Page } from "../frame/Page";
import { fromHere, go, path } from "../frame/route";
import { IconButton } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { ShapeView } from "./ShapeView";
import { noContent } from "./state";
import { useShownViews } from "./useShownViews";

/** One plugin view on a page of its own. */
export function ViewPage({ viewId }: { viewId: string }) {
  const { views } = useShownViews();
  const view = views?.find((v) => v.id === viewId);
  const { data, isError, isFetching, refetch } = useViewData(viewId);
  if (views && !view) {
    return (
      <Page>
        <p className="none pad">插件未启用</p>
      </Page>
    );
  }
  const problem = data?.error || isError;
  return (
    <Page>
      <div className="page" aria-busy={isFetching}>
        <div className="hero">
          {view ? <PluginMark icon={view.icon} id={view.plugin_id} size="l" /> : null}
          <h1>{view?.title}</h1>
          <span className="sp" />
          <IconButton icon="refresh" label="刷新" onClick={() => void refetch()} />
          {view ? <IconButton icon="sliders" label={`${view.plugin_name} 的设置`} onClick={() => go(fromHere(path("plugins", view.plugin_id)))} /> : null}
        </div>
        {problem ? (
          <p className="none pad">
            {noContent(data?.error)}{" "}
            <button type="button" className="tx" onClick={() => void refetch()}>
              重试
            </button>
          </p>
        ) : data ? (
          <div className="widget">
            <ShapeView shape={data.data} />
          </div>
        ) : (
          <p className="none pad">
            <span className="spin" />
          </p>
        )}
      </div>
    </Page>
  );
}
