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
  default: "开启时需在浏览器中授权",
  denied: "已被浏览器阻止，请在网站设置中允许",
  unsupported: "浏览器不支持",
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
  const nameOf = (channel: string) => (channel === WEB ? "仅网页" : `${channels?.find((c) => c.id === channel)?.label ?? channel} 私聊`);
  const markOf = (channel: string) =>
    channel === WEB ? <Icon name="web" /> : <PluginMark icon={plugins?.find((p) => p.channels?.includes(channel))?.icon} id={channel} />;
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
      <Section title="待确认通知" />
      <Card>
        <Row title="通知渠道" about={silent(now) ? <span className="bad">请先向该机器人发送一条消息</span> : null}>
          <Pick
            label={`通知渠道：${nameOf(now)}`}
            onOpen={(at) =>
              shell.menu(
                at,
                (general.notify_choices ?? [WEB]).map((c) => ({
                  label: nameOf(c),
                  detail: silent(c) ? "未建立会话" : undefined,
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
        <Row title="浏览器通知" about={WHY[browser.permission]}>
          <Switch
            label="浏览器通知"
            on={browser.on}
            disabled={browser.permission === "denied" || browser.permission === "unsupported"}
            onChange={browser.set}
          />
        </Row>
      </Card>
      <Section title="免打扰" />
      <Card>
        <Row title="夜间免打扰" about="结束后汇总发送，紧急通知除外">
          <Switch label="夜间免打扰" on={quiet.on} onChange={(on) => void change({ quiet_hours: { on } })} />
        </Row>
        {quiet.on ? (
          <Row title="时段">
            {time("from", "开始时间")}
            <span className="v">至</span>
            {time("to", "结束时间")}
          </Row>
        ) : null}
      </Card>
    </>
  );
}
