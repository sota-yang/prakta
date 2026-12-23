import { useProjects } from "../api/queries";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
import { Icon } from "../icons";
import { Button, IconButton } from "../ui/controls";
import { Card, Hero } from "../ui/rows";
import { shortWhen } from "../ui/when";
import { useAddProject } from "./useAddProject";
import { useProjectMenu } from "./useProjectMenu";

/** Where the code is that Bots may change. */
export function ProjectsPage() {
  const projects = useProjects().data?.items;
  const add = useAddProject();
  const menu = useProjectMenu();
  return (
    <Page>
      <div className="page mid">
        <Hero title="项目" about="代码放在哪，Bot 在里面开分支改">
          <Button size="md" icon="plus" onClick={add.open}>
            添加项目
          </Button>
        </Hero>
        <Card empty={projects ? "还没有。加一个代码仓库进来，就能让 Bot 改它。" : ""}>
          {projects?.map((p) => (
            <div
              key={p.id}
              className="crow"
              onContextMenu={(e) => {
                e.preventDefault();
                menu(p, { x: e.clientX, y: e.clientY });
              }}
            >
              <button type="button" className="line tr" onClick={() => go(path("r", p.id))}>
                <Icon name="folder" />
                <span className="x">
                  <span className="el">{p.id}</span>
                  <small className="el mono">{p.path}</small>
                </span>
                <span className="mut pj">{p.machine_name}</span>
                <span className="mut d">{p.last_active_at ? shortWhen(p.last_active_at) : ""}</span>
              </button>
              <IconButton small icon="more" label={`「${p.id}」的更多操作`} aria-haspopup="menu" onClick={(e) => menu(p, e.currentTarget)} />
            </div>
          ))}
        </Card>
      </div>
      {add.dialog}
    </Page>
  );
}
