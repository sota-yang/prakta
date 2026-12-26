import { useAbout, useLogout } from "../api/queries";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { Button, Switch } from "../ui/controls";
import { Card, Row, Section } from "../ui/rows";
import { SavedInput } from "../ui/SavedText";
import { clock, dayName, shortWhen } from "../ui/when";
import { useGeneral } from "./useGeneral";

/** `今天 04:00`, `12 月 3 日`. */
const at = (time: string) => (dayName(time) === "今天" ? `今天 ${clock(time)}` : shortWhen(time));

export function AboutPart() {
  const { general, change } = useGeneral();
  const about = useAbout().data;
  const shell = useShell();
  const logout = useLogout().mutateAsync;
  const backup = about?.ops?.backup;
  if (!general || !about) return null;
  const commit = about.ops?.server.commit?.slice(0, 7);
  return (
    <>
      <Section title="更新" />
      <Card>
        <Row title="当前版本">
          <span className="v mono">{[about.prakta, commit].filter(Boolean).join("，")}</span>
        </Row>
        <Row
          title="自动更新"
          about={
            general.rollback_verified || general.self_upgrade ? (
              "发现新版本后自动安装，失败时自动回退"
            ) : (
              <>
                需先在服务器上运行 <span className="mono">prakta ops verify-rollback</span>
              </>
            )
          }
        >
          <Switch
            label="自动更新"
            on={!!general.self_upgrade}
            disabled={!general.self_upgrade && !general.rollback_verified}
            onChange={(on) => void change({ self_upgrade: on })}
          />
        </Row>
      </Card>
      <Section title="备份" about="每天夜间一次" />
      <Card>
        <Row title="上次备份">
          <span className={backup?.last_at ? "v ok" : "v"}>{backup?.last_at ? at(backup.last_at) : "暂无"}</span>
        </Row>
        <Row title="备份目录">
          <SavedInput
            className="in wide mono"
            label="备份目录"
            spellCheck={false}
            value={general.backup_dir}
            required
            onSave={(dir) => change({ backup_dir: dir.trim() })}
          />
        </Row>
      </Card>
      <Section title="其他" />
      <Card>
        <Row title="初始设置" about="默认模型，检测可启用的插件">
          <Button onClick={() => go("start")}>打开</Button>
        </Row>
        <Row title="数据目录">
          <span className="v mono">{about.data_dir}</span>
        </Row>
        <Row title="退出登录" about="仅退出此浏览器">
          <Button
            onClick={() =>
              void shell
                .ask({ title: "退出登录？", note: "再次使用需输入登录令牌。", confirm: "退出", submit: () => logout() })
                .catch((error: unknown) => shell.failed(error))
            }
          >
            退出
          </Button>
        </Row>
      </Card>
    </>
  );
}
