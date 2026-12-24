# ruff: noqa: RUF001
"""What can be set up: how a Bot, a plugin or a skill is right now, how one
part of it is put back, and what the main Bot is told about it.

A state is ``{key: part}``; a part has the ``value`` undo writes back, and
``title`` and ``shown`` for the owner. Where one side of a comparison lacks the
part, ``absent`` says what that means. No secret is ever in a state, only that
it is set."""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from prakta.agents import Agents
from prakta.plugins import Plugins
from prakta.routing import Routing
from prakta.schedules import Schedules

State = dict[str, dict[str, Any]]

MODES = {"allow": "自动执行", "ask": "需确认", "off": "禁用"}
EFFORTS = {
    "minimal": "最低",
    "low": "低",
    "medium": "中",
    "high": "高",
    "xhigh": "极高",
    "max": "最高",
    "ultra": "超强",
}
#: Larger files are no text somebody compares.
FILE_CHARS = 200_000
MAIN = "SKILL.md"


def part(title: str, value: Any, shown: str = "", *, absent: str = "", long: bool = False) -> Any:
    return {
        "title": title,
        "value": value,
        "shown": shown or ("" if value is None else str(value)),
        "absent": absent,
        "long": long,
    }


class Subject(Protocol):
    """One kind of thing. Every method raises :class:`KeyError` when there is
    no such thing."""

    async def name(self, subject_id: str) -> str: ...

    async def state(self, subject_id: str) -> State: ...

    async def put(self, subject_id: str, key: str, value: Any) -> None: ...

    async def about(self, subject_id: str) -> str: ...


def _texts(folder: Path, relative_to: Path) -> dict[str, str]:
    out = {}
    for file in sorted(folder.rglob("*")) if folder.is_dir() else ():
        if file.is_symlink() or not file.is_file():
            continue
        try:
            text = file.read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if len(text) <= FILE_CHARS:
            out[file.relative_to(relative_to).as_posix()] = text
    return out


def _listed(state: State) -> list[str]:
    """The parts as the Bot reads them, the long texts last."""
    lines = [f"- {p['title']}: {p['shown']}" for p in state.values() if not p["long"]]
    for p in state.values():
        if p["long"]:
            lines += ["", f"{p['title']}:", "<<<", p["shown"].strip(), ">>>"]
    return lines


class BotSubject:
    def __init__(
        self, agents: Agents, plugins: Plugins, schedules: Schedules, routing: Routing
    ) -> None:
        self.agents = agents
        self.plugins = plugins
        self.schedules = schedules
        self.routing = routing

    async def name(self, subject_id: str) -> str:
        return (await self.agents.get_agent(subject_id)).name

    async def state(self, subject_id: str) -> State:
        info = await self.agents.get_agent(subject_id)
        soul = await self.agents.read_soul(subject_id)
        out: State = {"persona": part("指令", soul.body, long=True)}
        for key, title, value, shown, absent in (
            ("name", "名称", info.name, "", ""),
            ("description", "描述", info.description or None, "", ""),
            ("model", "模型", info.model, "", "默认模型"),
            ("effort", "推理强度", info.effort, EFFORTS.get(info.effort or "", ""), "默认"),
            ("color", "颜色", info.color, "", ""),
            ("icon", "图标", info.icon, "", ""),
            ("paused", "状态", info.paused or None, "已暂停", "运行中"),
        ):
            if value is not None:
                out[key] = part(title, value, shown, absent=absent)
            elif absent:
                out[key] = part(title, None, absent, absent=absent)
        out |= self._granted(subject_id)
        for name in sorted(self.plugins.grants.skills_off(subject_id)):
            out[f"skill/{name}"] = part(f"技能「{name}」", True, "停用", absent="启用")
        home = self.agents.agent_dir(subject_id)
        for path, text in _texts(home / "skills", home).items():
            title = path.removeprefix("skills/").removesuffix(f"/{MAIN}")
            out[f"file/{path}"] = part(f"技能「{title}」", text, long=True)
        for row in await self.schedules.list_schedules(agent_id=subject_id):
            shown = "\n".join(
                [
                    f"{row['when'] or '未设置时间'}{'' if row['enabled'] else '（停用）'}",
                    row["message"] or "",
                ]
            )
            out[f"automation/{row['id']}"] = part(
                f"自动化「{row['title']}」", _schedule_spec(row), shown.strip(), long=True
            )
        for row in await self.routing.list_bindings(agent_id=subject_id):
            wake = {"mention": "被 @ 时回复", "every_message": "回复每条消息"}
            spec = {k: row[k] for k in _BINDING if row[k] is not None}
            said = [wake.get(row["wake_mode"] or "", "回复")]
            said += [] if row["enabled"] else ["停用"]
            said += [row["group_note"]] if row["group_note"] else []
            title = f"渠道「{row['match']}」"
            out[f"chat/{row['id']}"] = part(title, spec, "，".join(said), absent="不回复")
        return out

    def _granted(self, bot: str) -> State:
        out: State = {}
        grants = self.plugins.grants
        for row in self.plugins.bot_plugins(bot):
            plugin, name = row["plugin_id"], row["name"]
            if not row["on"]:
                out[f"plugin/{plugin}"] = part(f"插件「{name}」", "off", "禁用", absent="启用")
            for action in row["actions"]:
                key = action["id"].split(".", 1)[1]
                picked = grants.picked(bot, plugin, key)
                shown = MODES[action["mode"]]
                out[f"action/{action['id']}"] = part(
                    f"{name}：{action['title']}", picked, shown, absent="默认"
                )
            own = grants.values(bot, plugin)
            for field in row["fields"]:
                value = own.get(field["key"])
                out[f"value/{plugin}/{field['key']}"] = part(
                    f"{name}：{field['title']}", value, _shown(field, value), absent="默认"
                )
        return out

    async def put(self, subject_id: str, key: str, value: Any) -> None:
        kind, _, rest = key.partition("/")
        if key == "persona":
            await self.agents.write_soul_body(subject_id, value)
        elif key == "paused":
            await self.agents.set_paused(subject_id, bool(value))
        elif not rest:
            await self.agents.set_header(subject_id, key, value)
        elif kind == "plugin":
            await self.plugins.set_bot_plugin(subject_id, rest, on=value != "off")
        elif kind == "action":
            plugin, action = rest.split(".", 1)
            await self.plugins.set_bot_plugin(subject_id, plugin, actions={action: value})
        elif kind == "value":
            plugin, name = rest.split("/", 1)
            await self.plugins.set_bot_plugin(subject_id, plugin, values={name: value})
        elif kind == "skill":
            await self.plugins.set_bot_skill(subject_id, rest, on=not value)
        elif kind == "file":
            path = f"agents/{subject_id}/{rest}"
            await self.agents.write_files({path: value}, message=f"Restore {path}")
        elif kind == "automation":
            await self._put_schedule(rest, value)
        elif kind == "chat":
            await self._put_binding(rest, value)

    async def _put_schedule(self, schedule_id: str, spec: Mapping[str, Any] | None) -> None:
        there = {row["id"] for row in await self.schedules.list_schedules()}
        if spec is None:
            await self.schedules.delete(schedule_id)
        elif schedule_id not in there:
            await self.schedules.create(spec, schedule_id=schedule_id)
        else:
            fixed = ("plugin_id", "job", "event")
            changes = {k: v for k, v in spec.items() if k not in fixed}
            await self.schedules.update(schedule_id, changes)

    async def _put_binding(self, binding_id: str, spec: Mapping[str, Any] | None) -> None:
        there = {row["id"] for row in await self.routing.list_bindings()}
        if spec is None:
            await self.routing.delete_binding(binding_id)
        elif binding_id in there:
            await self.routing.update_binding(binding_id, dict(spec))
        else:
            await self.routing.create_binding(dict(spec))

    async def about(self, subject_id: str) -> str:
        name = await self.name(subject_id)
        lines = [f'This is about the Bot "{name}" (id `{subject_id}`). As it is now:']
        return "\n".join([*lines, *_listed(await self.state(subject_id))])


_BINDING = (
    "agent_id", "channel", "chat_id", "chat_title", "match", "match_type", "wake_mode",
    "group_note", "allowlist", "enabled",
)  # fmt: skip


def _schedule_spec(row: Mapping[str, Any]) -> dict[str, Any]:
    keys = ("title", "agent_id", "cron", "timezone", "message", "event", "job", "session_id")
    spec = {k: row[k] for k in keys if row[k]} | {"enabled": row["enabled"]}
    if row["kind"] == "job":
        spec["plugin_id"] = row["plugin_id"]
    return spec


def _shown(field: Mapping[str, Any], value: Any) -> str:
    if value in (None, "", []):
        return "默认" if field.get("scope") == "bot" else "未填写"
    if isinstance(value, bool):
        return "开" if value else "关"
    if isinstance(value, list):
        return "、".join(str(v) for v in value)
    for option in field.get("options") or ():
        if option.get("value") == value:
            return str(option.get("label") or value)
    return str(value)


class PluginSubject:
    def __init__(self, agents: Agents, plugins: Plugins) -> None:
        self.agents = agents
        self.plugins = plugins

    async def name(self, subject_id: str) -> str:
        return str((await self.plugins.get(subject_id))["name"])

    async def state(self, subject_id: str) -> State:
        plugin = await self.plugins.get(subject_id)
        settings = await self.plugins.settings(subject_id)
        out: State = {}
        for field in settings["fields"]:
            value = settings["values"].get(field["key"])
            out[f"setting/{field['key']}"] = part(
                field["title"],
                value,
                _shown(field, value),
                absent="未填写",
                long=field["type"] == "text" and bool(value),
            )
        there = set(settings["secrets_configured"])
        for field in settings["secret_fields"]:
            given = field["key"] in there
            out[f"secret/{field['key']}"] = part(
                field["title"], given, "已填写" if given else "未填写", absent="未填写"
            )
        grants = self.plugins.grants
        for info in await self.agents.list_agents():
            if not grants.uses(info.id, subject_id):
                out[f"bot/{info.id}"] = part(f"Bot「{info.name}」", "off", "禁用", absent="启用")
            for action in self.plugins.actions():
                if action.plugin != subject_id or "bot" not in action.by:
                    continue
                if picked := grants.picked(info.id, subject_id, action.name):
                    out[f"action/{info.id}/{action.name}"] = part(
                        f"{info.name}：{action.title}", picked, MODES[picked], absent="默认"
                    )
        # Last, so that what it needs is back before it is turned on again.
        on = bool(plugin["enabled"])
        out["enabled"] = part("状态", on, "已启用" if on else "未启用", absent="未安装")
        return out

    async def put(self, subject_id: str, key: str, value: Any) -> None:
        kind, _, rest = key.partition("/")
        if key == "enabled":
            await (self.plugins.enable if value else self.plugins.disable)(subject_id)
        elif kind == "setting":
            await self.plugins.update_settings(subject_id, {rest: value})
        elif kind == "secret" and not value:
            await self.plugins.update_settings(subject_id, {rest: ""})
        elif kind == "bot":
            await self.plugins.set_bot_plugin(rest, subject_id, on=value != "off")
        elif kind == "action":
            bot, action = rest.split("/", 1)
            await self.plugins.set_bot_plugin(bot, subject_id, actions={action: value})

    async def about(self, subject_id: str) -> str:
        plugin = await self.plugins.get(subject_id)
        settings = await self.plugins.settings(subject_id)
        there = set(settings["secrets_configured"])
        lines = [
            f'This is about the plugin "{plugin["name"]}" (id `{subject_id}`), which is '
            f"{'on' if plugin['enabled'] else 'off'}. {plugin['desc']}",
        ]
        if plugin["problems"]:
            lines += ["What is wrong with it: " + "; ".join(plugin["problems"])]
        if settings["fields"]:
            lines += ["Settings (key, title, value now):"]
        for field in settings["fields"]:
            said = [f"{field['key']} ({field['title']}): {settings['values'].get(field['key'])!r}"]
            said += ["required"] if field.get("required") else []
            options = [str(o.get("value")) for o in field.get("options") or ()]
            said += [f"one of {', '.join(options)}"] if options else []
            said += [str(field["description"])] if field.get("description") else []
            lines += ["- " + " — ".join(said)]
        if settings["secret_fields"]:
            lines += ["Secrets (key, title):"]
        for field in settings["secret_fields"]:
            said = [f"{field['key']} ({field['title']}): "]
            said[0] += "set" if field["key"] in there else "not set"
            said += ["required"] if field.get("required") else []
            said += [str(field["description"])] if field.get("description") else []
            lines += ["- " + " — ".join(said)]
        if guide := self.plugins.guide(subject_id):
            lines += ["", "How to set it up, by its author:", "<<<", guide.strip(), ">>>"]
        return "\n".join(lines)


class SkillSubject:
    """``shared:<name>`` or ``<bot>:<name>``. A plugin's own (``plugin:…``) can
    be talked about, but is changed with its plugin only."""

    def __init__(self, agents: Agents, plugins: Plugins) -> None:
        self.agents = agents
        self.plugins = plugins

    def _folder(self, subject_id: str) -> tuple[str, str, Path]:
        owner, _, name = subject_id.partition(":")
        if owner == "plugin":
            owner, _, name = name.partition(":")
            dirs = self.plugins.plugin_skill_dirs()
            base = next((Path(d) for d, plugin in dirs.items() if plugin == owner), None)
            owner = f"plugin:{owner}"
        elif owner == "shared":
            base = self.agents.data_dir / "skills"
        else:
            base = self.agents.agent_dir(owner) / "skills"
        # A name is one folder, never a way out of ``base``.
        if base is None or not name or "/" in name or name.startswith("."):
            raise KeyError(f"no skill {subject_id!r}")
        if not (base / name).is_dir():
            raise KeyError(f"no skill {subject_id!r}")
        return owner, name, base / name

    async def name(self, subject_id: str) -> str:
        return self._folder(subject_id)[1]

    async def state(self, subject_id: str) -> State:
        owner, name, folder = self._folder(subject_id)
        if owner.startswith("plugin:"):
            return {}
        out = {
            f"file/{path}": part("内容" if path == MAIN else path, text, long=True)
            for path, text in _texts(folder, folder).items()
        }
        for info in await self.agents.list_agents():
            if name in self.plugins.grants.skills_off(info.id):
                out[f"bot/{info.id}"] = part(f"Bot「{info.name}」", True, "停用", absent="启用")
        return out

    async def put(self, subject_id: str, key: str, value: Any) -> None:
        owner, _, name = subject_id.partition(":")
        kind, _, rest = key.partition("/")
        if kind == "bot":
            await self.plugins.set_bot_skill(rest, name, on=not value)
        elif owner != "shared":
            path = f"agents/{owner}/skills/{name}/{rest}"
            await self.agents.write_files({path: value}, message=f"Restore {path}")
        elif value is None:
            folder = self.agents.data_dir / "skills" / name
            (folder / rest).unlink(missing_ok=True)
            if not any(folder.rglob("*")):
                shutil.rmtree(folder, ignore_errors=True)
        else:
            file = self.agents.data_dir / "skills" / name / rest
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(value, "utf-8")

    async def about(self, subject_id: str) -> str:
        owner, name, folder = self._folder(subject_id)
        lines = [f"This is about the skill `{name}`; its files are in {folder}."]
        if owner.startswith("plugin:"):
            lines += ["It comes with a plugin and is read-only: explain it, don't change it."]
        for path, text in _texts(folder, folder).items():
            lines += ["", f"{path}:", "<<<", text.strip(), ">>>"]
        return "\n".join(lines)
