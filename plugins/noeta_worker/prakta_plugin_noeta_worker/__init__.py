# ruff: noqa: RUF001
"""The noeta CLI as a Prakta worker (Decisions 16-18, 21).

noeta's headless mode speaks Claude Code's stream-json protocol, so this
worker drives it with the shared :class:`prakta_sdk.StreamJsonClient`
(``dialect="noeta"``: queued mid-turn messages, 32-hex session ids). The
permission mode is always explicit because noeta defaults to
``bypassPermissions``. A read-only run is never offered the file-editing tools,
and its commands run in a sandbox without a network that writes to their temporary
directory only; a noeta too old for that runs them in ``plan`` mode.

It runs on the models connected to Prakta: each launch looks up where the
picked one is reached and hands noeta its address, format and key in the
environment, never on the command line or in the run's saved state. The
plugin's own settings can name another source.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import shlex
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from prakta_sdk import (
    SERVER_ONLY_SKILLS,
    CheckResult,
    ConnectedModel,
    Machine,
    ModelInfo,
    PluginContext,
    Run,
    StreamJsonClient,
    StreamSpec,
    TerminalSession,
    Worker,
    capture,
    home_path,
    install_skill_plugin,
)

DEFAULTS: dict[str, str] = {
    "home": "~/.prakta/workers/noeta",
    "permission_mode": "auto",
}

#: The daemon may itself run inside a Claude Code session; inherited
#: CLAUDE*/ANTHROPIC_* credentials would redirect or authenticate the noeta
#: worker. Unset them except the ones Prakta explicitly sets (PRAKTA_KEEP).
SCRUB = (
    "for v in $(env | awk -F= '/^(CLAUDE|ANTHROPIC_)[A-Za-z0-9_]*=/{print $1}'); do "
    'case " $PRAKTA_KEEP " in *" $v "*) ;; *) unset "$v" ;; esac; done; '
    # Its home holds conversations; a file written into it first left it open to others.
    '[ -d "$NOETA_HOME" ] && chmod 700 "$NOETA_HOME"; '
    'unset PRAKTA_KEEP; exec "$@"'
)
#: Puts a noeta in front of the arguments: the one named first, the copy that
#: ships with Prakta and is only on its own machine, else the one on the PATH.
FIND = 'shipped=$1; shift; [ -x "$shipped" ] || shipped=noeta; set -- "$shipped" "$@"; '
SHIPPED = str(Path(sys.executable).with_name("noeta"))
#: What noeta takes a model to write at most while it has no row of it.
ASSUMED_OUTPUT = 16_384
#: The models that take their output limit under another name over Chat
#: Completions; noeta asks a model it has a row of that way only by ``efforts``.
OPENAI_REASONING = ("o1", "o3", "o4", "gpt-5")
EFFORTS = ("low", "medium", "high", "xhigh", "max")

#: Prakta's private files on the worker machine: the server's secrets and
#: data, the daemon's join credentials and backup copies. The worker's own
#: ``~/.prakta/workers/noeta/`` home stays allowed. noeta reads the same
#: Claude-Code-style ``permissions.deny`` settings and ``~/`` patterns.
DENY_RULES: tuple[str, ...] = (
    "Read(~/.prakta/secrets.json)",
    "Read(~/.prakta/machine/**)",
    "Read(~/.prakta/backups/**)",
    "Read(~/.prakta/data/**)",
    "Edit(~/.prakta/secrets.json)",
    "Edit(~/.prakta/machine/**)",
    "Edit(~/.prakta/backups/**)",
    "Edit(~/.prakta/data/**)",
    # Defense in depth for direct shell reads (Read/Edit rules do not cover
    # Bash). Obfuscated reads (variables, interpreters) still reach the
    # permission prompt / sandbox; full command confinement is a follow-up.
    "Bash(cat*~/.prakta/secrets.json*)",
    "Bash(head*~/.prakta/secrets.json*)",
    "Bash(tail*~/.prakta/secrets.json*)",
    "Bash(more*~/.prakta/secrets.json*)",
    "Bash(less*~/.prakta/secrets.json*)",
    "Bash(nl*~/.prakta/secrets.json*)",
    "Bash(xxd*~/.prakta/secrets.json*)",
    "Bash(od*~/.prakta/secrets.json*)",
    "Bash(cp*~/.prakta/secrets.json*)",
    "Bash(mv*~/.prakta/secrets.json*)",
    "Bash(dd*~/.prakta/secrets.json*)",
    "Bash(tee*~/.prakta/secrets.json*)",
    "Bash(cat*~/.prakta/machine/***)",
    "Bash(head*~/.prakta/machine/***)",
    "Bash(tail*~/.prakta/machine/***)",
    "Bash(more*~/.prakta/machine/***)",
    "Bash(less*~/.prakta/machine/***)",
    "Bash(nl*~/.prakta/machine/***)",
    "Bash(xxd*~/.prakta/machine/***)",
    "Bash(od*~/.prakta/machine/***)",
    "Bash(cp*~/.prakta/machine/***)",
    "Bash(mv*~/.prakta/machine/***)",
    "Bash(dd*~/.prakta/machine/***)",
    "Bash(tee*~/.prakta/machine/***)",
    "Bash(cat*~/.prakta/backups/***)",
    "Bash(head*~/.prakta/backups/***)",
    "Bash(tail*~/.prakta/backups/***)",
    "Bash(more*~/.prakta/backups/***)",
    "Bash(less*~/.prakta/backups/***)",
    "Bash(nl*~/.prakta/backups/***)",
    "Bash(xxd*~/.prakta/backups/***)",
    "Bash(od*~/.prakta/backups/***)",
    "Bash(cp*~/.prakta/backups/***)",
    "Bash(mv*~/.prakta/backups/***)",
    "Bash(dd*~/.prakta/backups/***)",
    "Bash(tee*~/.prakta/backups/***)",
    "Bash(cat*~/.prakta/data/***)",
    "Bash(head*~/.prakta/data/***)",
    "Bash(tail*~/.prakta/data/***)",
    "Bash(more*~/.prakta/data/***)",
    "Bash(less*~/.prakta/data/***)",
    "Bash(nl*~/.prakta/data/***)",
    "Bash(xxd*~/.prakta/data/***)",
    "Bash(od*~/.prakta/data/***)",
    "Bash(cp*~/.prakta/data/***)",
    "Bash(mv*~/.prakta/data/***)",
    "Bash(dd*~/.prakta/data/***)",
    "Bash(tee*~/.prakta/data/***)",
)


#: Tools no run is offered: what outlives it or reaches past it. Nobody hears a
#: schedule or a wake-up of an engine that ended, its folder is the branch it was
#: given, and other sessions of the machine are not its business.
NOT_IN_A_RUN = (
    "CronCreate",
    "CronDelete",
    "CronList",
    "ScheduleWakeup",
    "EnterWorktree",
    "ExitWorktree",
    "ListAgents",
    "SendMessage",
    "Workflow",
)
#: Nor these a read-only one. Plan mode alone is not enough: an
#: approved ExitPlanMode leaves it, and the starting agent answers that ask.
READ_ONLY_DISALLOWED = (
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "EnterPlanMode",
    "ExitPlanMode",
)
#: The first noeta whose sandbox can close the working directory to writes. An
#: older one reads in plan mode, which refuses every command it cannot prove to
#: be reading and wants a plan instead of a report.
CONFINES = (1, 2, 7)
READ_ONLY_SANDBOX: Mapping[str, Any] = {
    "enabled": True,
    "autoAllowBashIfSandboxed": True,
    "allowUnsandboxedCommands": False,
    "filesystem": {"denyWrite": ["."]},
    # With the owner's logins at hand (``gh``), a request can write as well as a file can.
    "network": {"deniedDomains": ["*"]},
}
READ_ONLY_PROMPT = (
    "In this session you only read and report. Commands can write to $TMPDIR and nowhere else and "
    "have no network; WebFetch reads the web. Nobody is asked to allow more. Your last message is "
    "the report."
)


def with_tools(extra_args: Sequence[str], *, read_only: bool) -> list[str]:
    """``extra_args`` with the tools a run is not offered, in place of the list
    an older state carries."""
    kept, args = [], iter(extra_args)
    for arg in args:
        if arg == "--disallowedTools":
            next(args, None)
        else:
            kept.append(arg)
    denied = (*NOT_IN_A_RUN, *(READ_ONLY_DISALLOWED if read_only else ()))
    return [*kept, "--disallowedTools", ",".join(denied)]


def allow_rules() -> list[str]:
    """Pictures sent along with a message may be read; they lie outside the
    working directory. A rule must fit the file as it is named and as it is once
    links are followed, such as those of a home directory."""
    home = Path(os.environ.get("PRAKTA_HOME") or "~/.prakta").expanduser()
    folders = dict.fromkeys((home / "received", (home / "received").resolve()))
    return [f"Read(/{folder}/**)" for folder in folders]


def with_settings(extra_args: Sequence[str], *, confined: bool = False) -> list[str]:
    """Append the current inline settings pair, replacing an older one:
    the deny rules, and the sandbox of a read-only run.

    Attach rebuilds args from persisted launch state, which may carry an
    outdated ``--settings``; the current rules always win.
    """
    kept: list[str] = []
    skip_value = False
    for arg in extra_args:
        if skip_value:
            skip_value = False
            continue
        if arg == "--settings":
            skip_value = True
            continue
        kept.append(arg)
    return [
        *kept,
        "--settings",
        json.dumps(
            {
                "permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)},
                **({"sandbox": READ_ONLY_SANDBOX} if confined else {}),
            }
        ),
    ]


@dataclasses.dataclass(frozen=True, slots=True)
class NoetaSpec(StreamSpec):
    """``model`` is the one picked in Prakta, ``upstream_model`` what its
    source is asked for."""

    upstream_model: str = ""

    def command(self, session_id: str, *, resume: bool) -> list[str]:
        asked = dataclasses.replace(self, model=self.upstream_model or self.model)
        return StreamSpec.command(asked, session_id, resume=resume)


class NoetaRun(StreamJsonClient):
    """A noeta session whose every process is aimed at the model picked then."""

    def __init__(
        self, machine: Machine, aim: Callable[[StreamSpec], Awaitable[StreamSpec]]
    ) -> None:
        super().__init__(machine, dialect="noeta")
        self._aim = aim

    async def _launch(self, *, resume: bool, prompt: str) -> None:
        assert self._spec is not None
        self._spec = await self._aim(self._spec)
        await StreamJsonClient._launch(self, resume=resume, prompt=prompt)


class NoetaWorker(Worker):
    name = "noeta"

    def __init__(self, context: PluginContext | None = None) -> None:
        super().__init__(context)
        self._offered: tuple[ModelInfo, ...] = ()

    def setting(self, key: str) -> str:
        value = self.context.settings.get(key)
        return str(value) if value not in (None, "") else DEFAULTS.get(key, "")

    def models(self) -> Sequence[ModelInfo]:
        """What :meth:`offered` last found; before that, the configured one."""
        model = self.setting("model")
        return self._offered or ((_model_info(model),) if model else ())

    async def own_source(self) -> dict[str, str]:
        """The source named in the plugin's settings, as noeta's environment."""
        source = {
            "NOETA_PROVIDER": self.setting("provider"),
            "NOETA_BASE_URL": self.setting("base_url"),
            "NOETA_API_KEY": (
                await self.context.secret("NOETA_API_KEY") if self.context.secrets else ""
            ),
        }
        return {name: value for name, value in source.items() if value}

    async def offered(self) -> tuple[ModelInfo, ...]:
        """The models a run can be started with, the default one first."""
        connected = await self.context.models()
        configured = self.setting("model")
        listed = [_model_info(m.id, m.title or m.name) for m in connected]
        default = _find(connected, configured) if configured else next(iter(connected), None)
        if configured and (await self.own_source() or not connected):
            listed.insert(0, _model_info(configured))
        elif default is not None:
            listed.sort(key=lambda m: m.id != default.id)
        if listed and (default is not None or listed[0].id == configured):
            listed[0] = dataclasses.replace(listed[0], default=True)
        self._offered = tuple(listed)
        return self._offered

    async def reach(self, machine: Machine, model: str) -> tuple[str, str, dict[str, str]]:
        """How to run ``model`` (empty: the default one): its id here, what
        its source is asked for, and the environment that names the source."""
        configured = self.setting("model")
        wanted = model or configured
        own = await self.own_source()
        if own and wanted == configured:
            return wanted, wanted, own
        connected = await self.context.models()
        found = _find(connected, wanted) if wanted else next(iter(connected), None)
        if found is None:
            if wanted and connected and not own:
                raise ValueError(f"模型 {wanted} 没有连接")
            return wanted, wanted, own
        env = {
            "NOETA_PROVIDER": found.api,
            "NOETA_BASE_URL": found.base_url,
            # noeta does not start without a key, also where none is needed.
            "NOETA_API_KEY": found.api_key or "none",
        }
        headers = dict(found.headers)
        if found.api == "openai_responses":
            # noeta asks exactly this address, and sends the key Azure's way only.
            endpoint = found.base_url.rstrip("/").removesuffix("/responses")
            env["NOETA_BASE_URL"] = f"{endpoint}/responses"
            headers = {"Authorization": f"Bearer {found.api_key}", **headers}
        env |= await self._sending(machine, headers)
        return found.id, found.name, env | await self._sized(machine, found)

    async def _sending(self, machine: Machine, headers: Mapping[str, str]) -> dict[str, str]:
        """The environment for a noeta that sends ``headers``. It reads them
        only from the config file in its home, so it gets one of its own: the
        file names variables, and the values stay in the environment."""
        if not headers:
            return {}
        env = {f"PRAKTA_HEADER_{i}": value for i, value in enumerate(headers.values())}
        rows = [
            f"{json.dumps(h)} = {json.dumps(f'{{env:{v}}}')}"
            for h, v in zip(headers, env, strict=True)
        ]
        text = f"extra_headers = {{ {', '.join(rows)} }}\n"
        folder = f"{self.home(machine)}/headers-{hashlib.sha256(text.encode()).hexdigest()[:12]}"
        await machine.write_file(f"{folder}/config.toml", text)
        return {**env, "NOETA_HOME": folder}

    async def _sized(self, machine: Machine, model: ConnectedModel) -> dict[str, str]:
        """The environment that tells noeta how many tokens ``model`` takes,
        where the owner said so. Not where noeta knows the vendor by the name:
        it would then ask the model to think the way that vendor's oldest do."""
        chat = model.api == "openai_compat"
        if (
            not model.context_window
            or model.name.startswith("claude")
            or (model.name.startswith("gpt") and not chat)
        ):
            return {}
        row: dict[str, Any] = {
            "id": model.name,
            "context_window": model.context_window,
            "max_output_tokens": ASSUMED_OUTPUT,
        }
        if chat and model.name.startswith(OPENAI_REASONING):
            row["efforts"] = EFFORTS
        text = json.dumps({"models": [row]})
        name = f"models-{hashlib.sha256(text.encode()).hexdigest()[:12]}.json"
        path = f"{self.home(machine)}/{name}"
        await machine.write_file(path, text)
        return {"NOETA_MODELS_FILE": path}

    def home(self, machine: Machine) -> str:
        return home_path(machine, self.setting("home"))

    def environment(self, machine: Machine, source: Mapping[str, str]) -> dict[str, str]:
        home = self.home(machine)
        env = {"NOETA_HOME": home, "NOETA_STORE": f"sqlite:///{home}/tasks.db", **source}
        env["PRAKTA_KEEP"] = " ".join(sorted(env))
        return env

    def client(self, machine: Machine) -> NoetaRun:
        async def aim(spec: StreamSpec) -> StreamSpec:
            model, upstream, source = await self.reach(machine, spec.model)
            values = {f.name: getattr(spec, f.name) for f in dataclasses.fields(StreamSpec)}
            values |= {"model": model, "env": self.environment(machine, source)}
            return NoetaSpec(**values, upstream_model=upstream)

        return NoetaRun(machine, aim)

    def command(self) -> list[str]:
        if self.setting("command"):
            return ["sh", "-c", SCRUB, "prakta-noeta", *shlex.split(self.setting("command"))]
        return ["sh", "-c", FIND + SCRUB, "prakta-noeta", SHIPPED]

    def extra_args(self) -> list[str]:
        args: list[str] = []
        for path in self.setting("plugin_dirs").splitlines():
            if path.strip():
                args += ["--plugin-dir", path.strip()]
        return args

    async def confines(self, machine: Machine) -> bool:
        """Whether the machine's noeta can keep a whole run from writing."""
        env = self.environment(machine, {})
        said = await capture(machine, [*self.command(), "--version"], env=env)
        version = re.match(r"(\d+)\.(\d+)\.(\d+)", said.stdout.strip())
        return version is not None and tuple(map(int, version.groups())) >= CONFINES

    async def check(self, machine: Machine) -> CheckResult:
        env = self.environment(machine, {})
        version = await capture(machine, [*self.command(), "--version"], env=env)
        if version.code != 0:
            said = (version.stderr or version.stdout).strip()
            missing = version.code == 127 or not said
            return CheckResult(installed=False, detail="没有找到 noeta 命令" if missing else said)
        text = version.stdout.strip()
        models = await self.offered()
        own = await self.own_source()
        if models:
            detail = f"可用模型 {len(models)} 个"
        elif own:
            detail = "使用填写的模型服务"
        else:
            detail = "未配置模型：请在 设置 → 模型 中添加"
        if models and not any(m.default for m in models):
            detail = f"默认模型 {self.setting('model')} 没有连接"
        return CheckResult(
            installed=True,
            version=text.split()[0] if text else "",
            logged_in=bool(models or own),
            detail=detail,
            models=models,
        )

    async def found(self, machine: Machine) -> Sequence[TerminalSession]:
        return []  # noeta keeps sessions in SQLite with no live-process registry

    def spec(
        self,
        where: str,
        prompt: str,
        *,
        model: str,
        effort: str | None,
        read_only: bool,
        confined: bool,
        resume: str | None,
    ) -> StreamSpec:
        args = with_tools(self.extra_args(), read_only=read_only)
        if confined:
            args += ["--append-system-prompt", READ_ONLY_PROMPT]
        mode = "default" if confined else "plan"
        return StreamSpec(
            argv=self.command(),
            cwd=where,
            prompt=prompt,
            session_id=resume or "",
            resume=bool(resume),
            model=model,
            effort=effort or self.setting("effort"),
            permission_mode=mode if read_only else self.setting("permission_mode"),
            read_only=read_only,
            extra_args=with_settings(args, confined=confined),
        )

    async def start(
        self,
        machine: Machine,
        where: str,
        prompt: str,
        *,
        model: str,
        effort: str | None,
        read_only: bool,
        resume: str | None = None,
    ) -> Run:
        client = self.client(machine)
        spec = self.spec(
            where,
            prompt,
            model=model,
            effort=effort,
            read_only=read_only,
            confined=read_only and await self.confines(machine),
            resume=resume,
        )
        shared = await install_skill_plugin(
            machine,
            self.context.skill_dirs(),
            f"{self.home(machine)}/prakta-skills",
            exclude=SERVER_ONLY_SKILLS,
        )
        if shared:
            spec = dataclasses.replace(spec, extra_args=[*spec.extra_args, "--plugin-dir", shared])
        await client.start(spec)
        return client

    async def attach(
        self,
        machine: Machine,
        run_id: str,
        after_line: int = 0,
        *,
        state: Mapping[str, Any] | None = None,
    ) -> Run:
        if state is None:
            raise ValueError("noeta has no owner terminal sessions to attach")
        launch = dict(state.get("launch") or {})
        replayed = [str(a) for a in launch.get("extra_args") or []]
        planning = launch.get("permission_mode") == "plan"
        read_only = planning or bool(launch.get("read_only"))
        replayed = with_tools(replayed, read_only=read_only)
        spec = StreamSpec(
            argv=self.command(),
            cwd=str(launch.get("cwd") or ""),
            model=str(launch.get("model") or ""),
            effort=str(launch.get("effort") or ""),
            permission_mode=str(launch.get("permission_mode") or self.setting("permission_mode")),
            read_only=read_only,
            extra_args=with_settings(replayed, confined=read_only and not planning),
        )
        client = self.client(machine)
        await client.attach(spec, state, after_line)
        return client


def _model_info(model: str, title: str = "") -> ModelInfo:
    return ModelInfo(model, title or model, EFFORTS)


def _find(models: Sequence[ConnectedModel], wanted: str) -> ConnectedModel | None:
    """The one with that id, else with that upstream name."""
    return next(
        (m for m in models if m.id == wanted), next((m for m in models if m.name == wanted), None)
    )
