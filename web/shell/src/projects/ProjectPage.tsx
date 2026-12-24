import { useProjectNotes, useSaveProjectNotes } from "../api/projects";
import { useProjects } from "../api/queries";
import { useTaskList } from "../api/tasks";
import type { Project } from "../api/types";
import { Page, type PaneSpec } from "../frame/Page";
import { go, path, useRoute } from "../frame/route";
import { useSaving, useShell } from "../frame/shell";
import { NewTaskBox } from "../tasks/NewTaskBox";
import { byStart, useTaskLine } from "../tasks/progress";
import { TaskLine } from "../tasks/TaskLine";
import { Button, IconButton } from "../ui/controls";
import { SavedTextArea } from "../ui/SavedText";
import { Card, Hero, Row, Section } from "../ui/rows";
import { BranchesPane } from "./BranchesPane";
import { FilesPane } from "./FilesPane";
import { TerminalPane } from "./TerminalPane";
import { useProjectMenu } from "./useProjectMenu";

const SHOWN = 8;

/** One project: what is being done in it, and what Bots should know about it. */
export function ProjectPage({ projectId }: { projectId: string }) {
  const projects = useProjects().data?.items;
  const project = projects?.find((p) => p.id === projectId);
  if (!project) {
    return <Page>{projects ? <p className="none pad">项目不存在</p> : null}</Page>;
  }
  return <Project project={project} />;
}

function Project({ project }: { project: Project }) {
  const shell = useShell();
  const route = useRoute();
  const menu = useProjectMenu();
  const line = useTaskLine();
  const list = [...(useTaskList({ project: project.id }).data?.pages[0]?.items ?? [])].sort(byStart);
  const side = route.args[1];
  const open = (what: string) => {
    go(path("r", project.id, what), { replace: !!side });
    shell.pane.set(true);
  };
  return (
    <Page pane={paneOf(project, side, route.params)}>
      <div className="page">
        <Hero title={project.id} about={[project.path, project.machine_name ? project.machine_name : ""].filter(Boolean).join("，")}>
          <IconButton icon="more" label={`「${project.id}」的更多操作`} aria-haspopup="menu" onClick={(e) => menu(project, e.currentTarget)} />
        </Hero>
        <NewTaskBox draft={`r:${project.id}`} label={`描述要在 ${project.id} 中完成的任务`} projectId={project.id} />
        {list.length ? (
          <Section title="任务">
            <Card>
              {list.slice(0, SHOWN).map((t) => (
                <TaskLine key={t.id} task={t} line={line} inProject />
              ))}
            </Card>
            {list.length > SHOWN ? (
              <button type="button" className="more" onClick={() => go(`tasks?project=${encodeURIComponent(project.id)}`)}>
                查看全部
              </button>
            ) : null}
          </Section>
        ) : null}
        <NotesBox projectId={project.id} />
        <Section title="更多">
          <Card>
            <Row title="分支">
              <Button kind="quiet" onClick={() => open("branches")}>
                {project.branch_count ? `查看（${project.branch_count}）` : "查看"}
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
  const saving = useSaving();
  const notes = useProjectNotes(projectId).data;
  const save = useSaveProjectNotes(projectId).mutateAsync;
  return (
    <Section title="项目指令">
      {notes === undefined ? null : (
        <SavedTextArea
          label="项目指令"
          value={notes}
          rows={3}
          placeholder="例如：修改后运行测试，提交说明使用英文"
          className="soul"
          onSave={(text) => saving(save(text), "已保存")}
        />
      )}
    </Section>
  );
}
