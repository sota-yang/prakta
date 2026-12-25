import { LIVE_TOPICS } from "../api/liveCache";
import { useLiveTopics } from "../api/LiveProvider";
import { BotPage } from "../bots/BotPage";
import { BotsPage } from "../bots/BotsPage";
import { NewBotPage } from "../bots/NewBotPage";
import { FocusPage } from "../today/FocusPage";
import { TodayPage } from "../today/TodayPage";
import { SessionPage } from "../conversation/SessionPage";
import { NewTaskPage } from "../tasks/NewTaskPage";
import { TaskPage } from "../tasks/TaskPage";
import { TasksPage } from "../tasks/TasksPage";
import { PluginPage } from "../plugins/PluginPage";
import { PluginsPage } from "../plugins/PluginsPage";
import { ViewPage } from "../plugins/ViewPage";
import { WorkshopPage } from "../plugins/WorkshopPage";
import { ProjectPage } from "../projects/ProjectPage";
import { ProjectsPage } from "../projects/ProjectsPage";
import { SettingsPage } from "../settings/SettingsPage";
import { SkillPage } from "../skills/SkillPage";
import { StartPage, useNotStarted } from "../start/StartPage";
import { cx } from "../ui/controls";
import { ErrorBoundary } from "../ui/ErrorBoundary";
import { useColumnStyle } from "./ColumnEdge";
import { ConnectionNotice } from "./ConnectionNotice";
import { LeftColumn } from "./LeftColumn";
import { useNotices } from "./notices";
import { Page } from "./Page";
import { useRoute, type Route } from "./route";
import { useShell } from "./shell";
import { ShellProvider } from "./ShellProvider";

/** The left column and the page the address names. */
export function Frame() {
  useLiveTopics(LIVE_TOPICS);
  return (
    <ShellProvider>
      <Columns />
    </ShellProvider>
  );
}

function Columns() {
  const shell = useShell();
  const route = useRoute();
  const notStarted = useNotStarted();
  const sized = useColumnStyle("side");
  useNotices();
  if (notStarted || route.page === "start") {
    return (
      <div id="app" className="noside">
        <StartPage />
        <ConnectionNotice />
      </div>
    );
  }
  // Not seen until it is known that it is not the way in that has to show; it loads meanwhile.
  return (
    <div id="app" className={cx(!shell.left.open && "noside", notStarted === undefined && "unsure")} data-sized style={shell.phone ? undefined : sized}>
      <LeftColumn />
      {shell.phone && shell.left.open ? <div className="scrim" onClick={shell.left.toggle} /> : null}
      <ErrorBoundary of={route} instead={<BrokenPage />}>
        <PageAt route={route} />
      </ErrorBoundary>
      <ConnectionNotice />
    </div>
  );
}

function BrokenPage() {
  return (
    <Page>
      <p className="none pad">
        页面加载失败
        <button type="button" className="tx" onClick={() => window.location.reload()}>
          重新加载
        </button>
      </p>
    </Page>
  );
}

function PageAt({ route }: { route: Route }) {
  const [id = "", tab, item] = route.args;
  switch (route.page) {
    case "today":
      return <TodayPage />;
    case "focus":
      return <FocusPage />;
    case "new":
      return <NewTaskPage />;
    case "tasks":
      return <TasksPage />;
    case "t":
      return <TaskPage key={id} taskId={id} />;
    case "bots":
      return id === "new" ? <NewBotPage /> : <BotsPage />;
    case "b":
      return <BotPage key={`${id}/${tab ?? ""}`} botId={id} tab={tab} item={item} />;
    case "skills":
      return id ? <SkillPage skillId={id} file={tab} /> : <PluginsPage />;
    case "plugins":
      return id === "new" ? <WorkshopPage /> : id ? <PluginPage pluginId={id} /> : <PluginsPage />;
    case "projects":
      return <ProjectsPage />;
    case "r":
      return <ProjectPage key={id} projectId={id} />;
    case "v":
      return <ViewPage key={id} viewId={id} />;
    case "set":
      return <SettingsPage part={route.args[0]} />;
    case "c":
      return <SessionPage key={id} sessionId={id} />;
    default:
      return (
        <Page>
          <p className="none pad">页面不存在</p>
        </Page>
      );
  }
}
