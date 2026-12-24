import { useChannels, usePlugins } from "../api/queries";
import { useBrowserNotices } from "../frame/notices";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { Pick, Switch } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import { SavedInput } from "../ui/SavedText";
import { useGeneral } from "./useGeneral";

const WEB = "web";
const WHY: Partial<Record<NotificationPermission | "unsupported", string>> = {
  default: "打开时浏览器会问你是否允许",
  denied: "浏览器拦住了，在浏览器的网站设置里允许它",
  unsupported: "这个浏览器不支持",
};

/** Where the owner is told that something waits for them, and when not. */
export function NoticesPart() {
  const shell = useShell();
  const { general, change } = useGeneral();
  const channels = useChannels().data?.items;
  const plugins = usePlugins().data?.items;
  const browser = useBrowserNotices();
  if (!general) return null;
  const quiet = { on: true, from: "23:00", to: "08:00", ...general.quiet_hours };
  const nameOf = (channel: string) => (channel === WEB ? "只在网页里" : `${channels?.find((c) => c.id === channel)?.label ?? channel} 私聊`);
  const markOf = (channel: string) =>
    channel === WEB ? <Icon name="web" /> : <PluginMark icon={plugins?.find((p) => p.channel === channel)?.icon} id={channel} />;
  const silent = (channel: string) => !!general.notify_unreachable?.includes(channel);
  const now = general.notify_channel;
  const time = (key: "from" | "to", label: string) => (
    <SavedInput
      className="in time"
      type="time"
      label={label}
      value={quiet[key]}
      required
      onSave={(at) => change({ quiet_hours: { [key]: at } })}
    />
  );
  return (
    <>
      <Section title="有事等你定时" />
      <Card>
        <Row title="同时发到" about={
            silent(now) ? (
              <span className="bad">先在那里给机器人发一句话，它才能找到你</span>
            ) : now === WEB ? (
              "选一个聊天软件，不开网页也能收到"
            ) : (
              "在那里直接回也行"
            )
          }>
          <Pick
            label={`同时发到：${nameOf(now)}`}
            onOpen={(at) =>
              shell.menu(
                at,
                (general.notify_choices ?? [WEB]).map((c) => ({
                  label: nameOf(c),
                  detail: silent(c) ? "还没跟它说过话" : undefined,
                  icon: markOf(c),
                  on: c === now,
                  run: () => void change({ notify_channel: c }),
                })),
              )
            }
          >
            {markOf(now)}
            <span className="el">{nameOf(now)}</span>
          </Pick>
        </Row>
        <Row title="浏览器弹窗" about={WHY[browser.permission] ?? "这个网页在后台时，有事等你或做完了会弹出来"}>
          <Switch
            label="浏览器弹窗"
            on={browser.on}
            disabled={browser.permission === "denied" || browser.permission === "unsupported"}
            onChange={browser.set}
          />
        </Row>
      </Card>
      <Section title="夜里" />
      <Card>
        <Row title="不打扰" about="攒到早上一起发。Bot 说等不了的急事照发">
          <Switch label="夜里不打扰" on={quiet.on} onChange={(on) => void change({ quiet_hours: { on } })} />
        </Row>
        {quiet.on ? (
          <Row title="从几点到几点">
            {time("from", "从几点")}
            <span className="v">到</span>
            {time("to", "到几点")}
          </Row>
        ) : null}
      </Card>
    </>
  );
}
