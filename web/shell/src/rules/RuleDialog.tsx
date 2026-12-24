import { useState } from "react";
import { usePluginEvents } from "../api/plugins";
import { useCreateSchedule, useUpdateSchedule } from "../api/queries";
import type { Schedule } from "../api/types";
import { reasonOf, useShell } from "../frame/shell";
import { Icon } from "../icons";
import { Button, Pick } from "../ui/controls";
import { Dialog } from "../ui/Dialog";
import { FieldRow } from "../ui/fields";
import { PluginMark } from "../ui/marks";
import { Row } from "../ui/rows";
import type { MenuEntry } from "../ui/Menu";
import { DAYS, MONTH_DAYS, readWhen } from "./whenText";

export interface RuleSpec {
  /** The rule to change; a new one without it. */
  rule?: Schedule;
  /** The Bot that does it; asked for without it. */
  botId?: string;
  /** What it waits for, when that is settled already. */
  event?: string;
}

const titleOf = (message: string) => {
  const line = message.trim().split("\n")[0]!;
  return line.length > 30 ? `${line.slice(0, 29)}…` : line;
};

/** When something happens, or at a time: what a Bot does without being asked. */
export function RuleDialog({ rule, botId, event: given, onClose }: RuleSpec & { onClose: () => void }) {
  const shell = useShell();
  const events = usePluginEvents().data?.items ?? [];
  const create = useCreateSchedule();
  const update = useUpdateSchedule();
  const read = readWhen(rule?.when);
  const [event, setEvent] = useState(rule?.event ?? given ?? "");
  const [day, setDay] = useState(read?.day ?? "每天");
  const [time, setTime] = useState(read?.time ?? "08:30");
  // A time said another way stays as it is until one is picked here.
  const [kept, setKept] = useState(rule?.when && !read && !rule.event ? rule.when : "");
  const [bot, setBot] = useState(botId ?? rule?.agent_id ?? "main");
  const [message, setMessage] = useState(rule?.message ?? "");
  const [asked, setAsked] = useState(false);
  const [problem, setProblem] = useState("");
  const chosen = events.find((e) => e.id === event);

  const pickWhen = (at: HTMLElement) => {
    const entries: MenuEntry[] = [{ label: "定时", icon: <Icon name="clock" />, on: !event, run: () => setEvent("") }];
    for (const e of events) {
      if (entries.length === 1) entries.push({ heading: "触发事件" });
      entries.push({
        label: e.title,
        detail: e.plugin_name,
        icon: <PluginMark icon={e.icon} id={e.plugin_id} />,
        on: e.id === event,
        run: () => setEvent(e.id),
      });
    }
    shell.menu(at, entries, events.length > 9 ? { find: "搜索触发事件" } : {});
  };
  const pickDay = (at: HTMLElement) => {
    const entry = (d: string, hidden?: boolean): MenuEntry => ({
      label: d,
      hidden,
      on: !kept && d === day,
      run: () => {
        setKept("");
        setDay(d);
      },
    });
    shell.menu(at, [...DAYS.map((d) => entry(d)), ...MONTH_DAYS.map((d) => entry(d, true))], { find: "搜索，例如：每月 1 日" });
  };
  const busy = create.isPending || update.isPending;
  const save = async () => {
    if (busy) return;
    if (!message.trim()) return setAsked(true);
    setProblem("");
    const when = kept || `${day} ${time}`;
    const same = { title: titleOf(message), message: message.trim(), agent_id: bot };
    try {
      if (rule) {
        await update.mutateAsync({ id: rule.id, body: { ...same, ...(event || kept ? {} : { when }) } });
      } else {
        await create.mutateAsync({ ...same, ...(event ? { event } : { when }), enabled: true });
      }
      onClose();
    } catch (error) {
      setProblem(reasonOf(error, "保存失败，请重试"));
    }
  };

  const title = rule ? "编辑自动化" : "添加自动化";
  return (
    <Dialog label={title} filled={message !== (rule?.message ?? "")} stays={busy} onClose={onClose}>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <h2>{title}</h2>
        <div>
          <Row title="触发条件">
            {/* What an existing rule waits for stays: another trigger is another rule. */}
            <Pick label="触发条件" disabled={!!rule} onOpen={pickWhen}>
              {chosen ? <PluginMark icon={chosen.icon} id={chosen.plugin_id} /> : null}
              <span className="el">{chosen?.title ?? (event || "定时")}</span>
            </Pick>
          </Row>
          {event ? null : (
            <Row title="时间">
              <Pick label="日期" onOpen={pickDay}>
                <span className="el">{kept || day}</span>
              </Pick>
              {kept ? null : (
                <input className="in num" type="time" name="time" aria-label="时间" value={time} onChange={(e) => setTime(e.target.value || time)} />
              )}
            </Row>
          )}
          {botId ? null : (
            <FieldRow field={{ key: "bot", title: "Bot", type: "bot", required: true }} value={bot} onChange={(v) => setBot(String(v))} />
          )}
          <FieldRow
            field={{ key: "message", title: "执行内容", type: "text", placeholder: "描述要执行的任务", required: true }}
            value={message}
            live
            problem={asked && !message.trim() ? "必填" : null}
            onChange={(v) => setMessage(String(v))}
          />
        </div>
        {problem ? (
          <p className="bad" role="alert">
            {problem}
          </p>
        ) : null}
        <div className="acts r">
          <Button size="md" disabled={busy} onClick={onClose}>
            取消
          </Button>
          <Button size="md" kind="pri" submit busy={busy}>
            保存
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
