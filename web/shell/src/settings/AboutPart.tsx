import { useAbout } from "../api/queries";
import { go } from "../frame/route";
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
  const backup = about?.ops?.backup;
  if (!general || !about) return null;
  const commit = about.ops?.server.commit?.slice(0, 7);
  return (
    <>
      <Section title="更新" />
      <Card>
        <Row title="现在的版本">
          <span className="v mono">{[about.prakta, commit].filter(Boolean).join("，")}</span>
        </Row>
        <Row
          title="自动更新"
          about={
            general.rollback_verified || general.self_upgrade ? (
              "有新版本时自己装上，装坏了自己退回来"
            ) : (
              <>
                先在服务器上运行 <span className="mono">prakta ops verify-rollback</span>，确认能退回旧版本，才能打开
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
      <Section title="备份" about="每天夜里一次" />
      <Card>
        <Row title="上一次">
          <span className={backup?.last_at ? "v ok" : "v"}>{backup?.last_at ? at(backup.last_at) : "还没有"}</span>
        </Row>
        <Row title="放在哪" about="服务器上的目录">
          <SavedInput
            className="in wide mono"
            label="备份放在哪"
            spellCheck={false}
            value={general.backup_dir}
            required
            onSave={(dir) => change({ backup_dir: dir.trim() })}
          />
        </Row>
      </Card>
      <Section title="别的" />
      <Card>
        <Row title="第一次打开时的引导" about="认识你，接上你在用的服务">
          <Button onClick={() => go("start")}>走一遍</Button>
        </Row>
        <Row title="数据放在哪">
          <span className="v mono">{about.data_dir}</span>
        </Row>
      </Card>
    </>
  );
}
