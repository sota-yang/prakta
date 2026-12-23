import { useProjectNotes, useSaveProjectNotes } from "../api/projects";
import { useProjects } from "../api/queries";
import { useTaskList } from "../api/tasks";
import type { Project } from "../api/types";
import { Page, type PaneSpec } from "../frame/Page";
import { go, path, useRoute } from "../frame/route";
import { useShell } from "../frame/shell";
import { NewTaskBox } from "../tasks/NewTaskBox";
import { useTaskLine } from "../tasks/progress";
import { TaskLine } from "../tasks/TaskLine";
import { Button, IconButton } from "../ui/controls";
import { SavedTextArea } from "../ui/SavedText";
import { Card, Hero, Row, Section } from "../ui/rows";
import { BranchesPane } from "./BranchesPane";
import { FilesPane } from "./FilesPane";
import { TerminalPane } from "./TerminalPane";
import { useProjectMenu } from "./useProjectMenu";

const SHOWN = 5;

/** One project: what is being done in it, and what Bots should know about it. */
export function ProjectPage({ projectId }: { projectId: string }) {
  const projects = useProjects().data?.items;
  const project = projects?.find((p) => p.id === projectId);
  if (!project) {
    return <Page>{projects ? <p className="none pad">没有这个项目，可能已经移除了</p> : null}</Page>;
  }
  return <Project project={project} />;
}

function Project({ project }: { project: Project }) {
  const shell = useShell();
  const route = useRoute();
  const menu = useProjectMenu();
  const line = useTaskLine();
  const tasks = useTaskList({ project: project.id, limit: 50 });
  const list = tasks.data?.pages.flatMap((p) => p.items) ?? [];
  const now = list.filter((t) => t.state !== "done" || !t.seen);
  const past = list.filter((t) => t.state === "done" && t.seen);
  const side = route.args[1];
  const open = (what: string) => {
    go(path("r", project.id, what), { replace: !!side });
    shell.pane.set(true);
  };
  return (
    <Page pane={paneOf(project, side, route.params)}>
      <div className="page">
        <Hero title={project.id} about={[project.path, project.machine_name ? `在${project.machine_name}上` : ""].filter(Boolean).join("，")}>
          <IconButton icon="more" label={`「${project.id}」的更多操作`} aria-haspopup="menu" onClick={(e) => menu(project, e.currentTarget)} />
        </Hero>
        <NewTaskBox draft={`r:${project.id}`} label={`要在 ${project.id} 里做什么`} projectId={project.id} />
        {now.length ? (
          <Section title="进行中" about={String(now.length)}>
            <Card>
              {now.map((t) => (
                <TaskLine key={t.id} task={t} line={line} inProject />
              ))}
            </Card>
          </Section>
        ) : null}
        {past.length ? (
          <Section title="做完的">
            <Card>
              {past.slice(0, SHOWN).map((t) => (
                <TaskLine key={t.id} task={t} line={line} inProject />
              ))}
            </Card>
            {past.length > SHOWN || tasks.hasNextPage ? (
              <button type="button" className="more" onClick={() => go(`tasks/done?project=${encodeURIComponent(project.id)}`)}>
                全部做完的
              </button>
            ) : null}
          </Section>
        ) : null}
        <NotesBox projectId={project.id} />
        <Section title="更多">
          <Card>
            <Row title="分支" about="还没合并的改动">
              <Button kind="quiet" onClick={() => open("branches")}>
                {project.branch_count ? `看 ${project.branch_count} 个` : "看看"}
              </Button>
            </Row>
            <Row title="文件">
              <Button kind="quiet" onClick={() => open("files")}>
                打开
              </Button>
            </Row>
            <Row title="终端" about={project.machine_name}>
              <Button kind="quiet" onClick={() => open("terminal")}>
                打开
              </Button>
            </Row>
          </Card>
        </Section>
      </div>
    </Page>
  );
}

function paneOf(project: Project, side: string | undefined, params: URLSearchParams): PaneSpec | null {
  const main = project.default_branch || "main";
  const branch = params.get("branch") ?? undefined;
  switch (side) {
    case "files":
      return {
        id: `files:${branch ?? main}:${params.get("file") ?? ""}`,
        body: <FilesPane project={project} branch={branch ?? main} file={params.get("file") ?? undefined} />,
        wide: true,
      };
    case "terminal":
      return { id: `terminal:${branch ?? main}`, body: <TerminalPane project={project} branch={branch ?? main} />, wide: true };
    case "branches":
      return { id: `branches:${branch ?? ""}`, body: <BranchesPane project={project} branch={branch} />, wide: !!branch };
    default:
      return null;
  }
}

function NotesBox({ projectId }: { projectId: string }) {
  const shell = useShell();
  const notes = useProjectNotes(projectId).data;
  const save = useSaveProjectNotes(projectId).mutateAsync;
  return (
    <Section title="给 Bot 看的说明" about="这个项目里的每个任务都会带上">
      {notes === undefined ? null : (
        <SavedTextArea
          label="给 Bot 看的说明"
          value={notes}
          rows={3}
          placeholder="比如：改完要跑测试，提交说明用英文"
          className="soul"
          onSave={(text) =>
            void save(text).then(
              () => shell.toast("存好了"),
              (error: unknown) => shell.failed(error, "没存上，请重试"),
            )
          }
        />
      )}
    </Section>
  );
}
