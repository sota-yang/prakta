import { useViewData } from "../api/plugins";
import type { ViewDescriptor } from "../api/types";
import { fromHere, go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { IconButton } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { ShapeView } from "./ShapeView";
import { noContent } from "./state";
import { useShownViews, type ViewPlace } from "./useShownViews";

/** One plugin view as a card, on 今天 or beside a conversation. */
export function Widget({ view, place, sessionId }: { view: ViewDescriptor; place: ViewPlace; sessionId?: string }) {
  const shell = useShell();
  const views = useShownViews();
  const { data, isError, isFetching, refetch } = useViewData(view.id, sessionId);
  const menu = (at: HTMLElement) =>
    shell.menu(at, [
      { label: "刷新", icon: <Icon name="refresh" />, run: () => void refetch() },
      view.places.includes("page") && { label: "打开", icon: <Icon name="upright" />, run: () => go(path("v", view.id)) },
      { label: `${view.plugin_name} 的设置`, icon: <Icon name="sliders" />, run: () => go(fromHere(path("plugins", view.plugin_id))) },
      "-",
      {
        label: "隐藏",
        icon: <Icon name="unseen" />,
        run: () => {
          views.show(view.id, place, false);
          shell.toast("已隐藏，可在插件页的「显示位置」中恢复");
        },
      },
    ]);
  return (
    <section className="widget" aria-label={view.title} aria-busy={isFetching}>
      <header>
        <PluginMark icon={view.icon} id={view.plugin_id} />
        <h3>{view.title}</h3>
        <span className="sp" />
        <IconButton small icon="more" label={`${view.title}的更多操作`} aria-haspopup="menu" onClick={(e) => menu(e.currentTarget)} />
      </header>
      {data?.error || isError ? (
        <p className="none pad">
          {noContent(data?.error)}{" "}
          <button type="button" className="tx" onClick={() => void refetch()}>
            重试
          </button>
        </p>
      ) : data ? (
        <ShapeView shape={data.data} sessionId={sessionId} />
      ) : (
        <p className="none pad">
          <span className="spin" />
        </p>
      )}
    </section>
  );
}
