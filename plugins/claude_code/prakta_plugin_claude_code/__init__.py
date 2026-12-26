# ruff: noqa: RUF001
"""Claude Code as a Prakta worker (Decisions 16-21).

Runs ``claude -p`` in stream-json mode through the shared
:class:`prakta_sdk.StreamJsonClient`, always with ``--permission-prompt-tool
stdio`` (without it every prompt is silently denied). A run that may write
starts in ``--permission-mode auto`` and goes on without its check where there
is none (:class:`ClaudeRun`). A read-only one is never offered the
file-editing tools; its commands run in the CLI's sandbox, closed to writes,
or, where the sandbox does not start, only when they are known to read. A run
uses the owner's config folder on that machine, with the login and settings in
it; with a key or an address filled in it uses Prakta's own
(:data:`OWN_DIR`). The environment is scrubbed of the daemon's
``CLAUDE*``/``ANTHROPIC_*`` variables except the ones set here.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from prakta_sdk import (
    EFFORTS,
    NEUTRAL_CWD,
    SERVER_ONLY_SKILLS,
    CheckResult,
    Machine,
    ModelInfo,
    PluginContext,
    Run,
    StreamJsonClient,
    StreamSpec,
    TerminalSession,
    Usage,
    Worker,
    ask_engine,
    capture,
    home_path,
    install_skill_plugin,
)

DEFAULTS: dict[str, str] = {
    "command": "claude",
}
#: Prakta's own config folder, for runs with a key. Skills and long prompts
#: are written here for every run, never into the owner's folder.
OWN_DIR = "~/.prakta/workers/claude-code"
#: Where the CLI looks when no folder is named.
OWNER_DIR = "~/.claude"
#: The config folder of a run, in what is kept of it.
FOLDER = "config_dir"
log = logging.getLogger(__name__)

#: Auth secrets, in the order they are preferred.
AUTH_SECRETS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
#: Prompts longer than this go through a file the first message points at.
LONG_PROMPT = 100_000
#: What the CLI's ``--effort`` takes, for models it does not describe itself.
CLI_EFFORTS = ("low", "medium", "high", "xhigh", "max")
#: The CLI's model aliases (each follows the newest model of its family),
#: with the quick pick they serve; used until the CLI listed its own.
ALIASES = (
    ("fable", "Fable"),
    ("opus", "Opus"),
    ("sonnet", "Sonnet"),
    ("haiku", "Haiku"),
)

#: Prakta's private files on the worker machine: the server's secrets and
#: data, the daemon's join credentials and backup copies. The worker's own
#: ``~/.prakta/workers/<name>/`` config stays allowed. ``~/`` is resolved by
#: the CLI against the machine running it, so the rules stay valid for
#: remote machines too.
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
#: Nor these a read-only one, which is to report and not to plan.
READ_ONLY_DISALLOWED = (
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "EnterPlanMode",
    "ExitPlanMode",
)
#: Fails where the CLI's sandbox would not start. Otherwise prints what a
#: read-only run must not write to, its folder and the repository's own. The
#: sandbox takes them only absolute and with links followed: ``.`` means the
#: folder of the settings, which for inline ones is the CLI's temporary folder.
CLOSED_TO_WRITES = (
    'if [ "$(uname)" != Darwin ]; then command -v socat >/dev/null && bwrap --die-with-parent '
    "--unshare-net --unshare-pid --ro-bind / / --dev /dev --proc /proc true || exit 1; fi; "
    'pwd -P; cd "$(git rev-parse --git-common-dir 2>/dev/null || echo .)" && pwd -P'
)
CONFINED_PROMPT = (
    "In this session you only read and report. Commands can write to $TMPDIR and nowhere else and "
    "have no network; WebFetch reads the web. Nobody is asked to allow more. Your last message is "
    "the report."
)
READ_ONLY_PROMPT = (
    "In this session you only read and report. Of commands, only those known to read are run, such "
    "as rg, cat, ls, git log and git diff, one at a time; scripts and tests are refused, and "
    "nobody is asked to allow more. Your last message is the report."
)
#: Needed at the start of a run for :class:`ClaudeRun` to leave ``auto`` later.
ALLOW_BYPASS = "--allow-dangerously-skip-permissions"


def sandbox(closed: Sequence[str]) -> dict[str, Any]:
    """The CLI's sandbox for a run that writes nowhere but its temporary
    folder; ``closed`` are the folders it could write to otherwise."""
    return {
        "enabled": True,
        "failIfUnavailable": True,
        "autoAllowBashIfSandboxed": True,
        "allowUnsandboxedCommands": False,
        "filesystem": {"denyWrite": list(closed)},
        # With the owner's logins at hand (``gh``), a request can write as well as a file can.
        "network": {"deniedDomains": ["*"]},
    }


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


def with_settings(
    extra_args: Sequence[str], *, confined: Mapping[str, Any] | None = None
) -> list[str]:
    """``extra_args`` with exactly one ``--settings``: the current rules and
    the sandbox ``confined``, or the one an older pair has.

    Attach rebuilds args from persisted launch state, whose rules may be older
    or missing; the current ones always win.
    """
    kept: list[str] = []
    args = iter(extra_args)
    for arg in args:
        if arg != "--settings":
            kept.append(arg)
            continue
        try:
            older = json.loads(next(args, "")).get("sandbox")
        except (ValueError, AttributeError):
            continue
        confined = confined or older
    settings: dict[str, Any] = {
        "permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)},
        **({"sandbox": confined} if confined else {}),
    }
    return [*kept, "--settings", json.dumps(settings)]


#: Unsets every inherited CLAUDE*/ANTHROPIC_* variable except those named in
#: PRAKTA_KEEP (the ones this worker sets), then runs the command.
SCRUB = (
    "for v in $(env | awk -F= '/^(CLAUDE|ANTHROPIC_)[A-Za-z0-9_]*=/{print $1}'); do "
    'case " $PRAKTA_KEEP " in *" $v "*) ;; *) unset "$v" ;; esac; done; '
    'unset PRAKTA_KEEP; exec "$@"'
)


def project_dir_name(cwd: str) -> str:
    """Claude's transcript directory name for a cwd."""
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def _as_root(machine: Machine) -> bool:
    return home_path(machine, "~") in ("/root", "/var/root")


class ClaudeRun(StreamJsonClient):
    """A Claude Code session that goes on where nothing checks its commands.

    In ``auto`` a model at Anthropic judges each command. Behind a relay there
    is mostly none, and the CLI then refuses every command. The run leaves
    ``auto`` at the first such refusal; the rules that deny hold as before.
    """

    #: The CLI's code for a refusal because nothing checks this session.
    UNCHECKED = "auto_mode_no_check_in_session"
    GO_ON = (
        "Commands run without that check from now on. Run again what was refused and go on with "
        "your task."
    )

    def __init__(
        self,
        machine: Machine,
        *,
        final_usage: Callable[[StreamJsonClient], Awaitable[Usage | None]],
        unchecked: Callable[[StreamSpec], None],
    ) -> None:
        super().__init__(machine, dialect="claude", final_usage=final_usage)
        self._unchecked = unchecked
        self._switch = ""

    async def _handle(self, msg: dict[str, Any]) -> None:
        await super()._handle(msg)
        spec = self._spec
        if spec is None:
            return
        reply = msg.get("response") or {}
        if msg.get("decision_reason_code") == self.UNCHECKED and spec.permission_mode == "auto":
            self._unchecked(spec)
            await self._leave_auto(unchecked_mode(self.machine))
        elif (
            msg.get("type") == "control_response"
            and reply.get("request_id") == self._switch
            and reply.get("subtype") == "error"
            and spec.permission_mode == "bypassPermissions"
        ):
            await self._leave_auto(ASKING)

    async def _leave_auto(self, mode: str) -> None:
        assert self._spec is not None
        self._spec = replace(self._spec, permission_mode=mode)
        self._switch = f"host_{uuid.uuid4().hex[:8]}"
        async with self._lock:
            if self._stdin_closed:
                return
            try:
                await self._write(
                    {
                        "type": "control_request",
                        "request_id": self._switch,
                        "request": {"subtype": "set_permission_mode", "mode": mode},
                    }
                )
                await self._write_user(self.GO_ON)
            except Exception as exc:  # noqa: BLE001 -- a machine raises errors of its own
                # Its machine is away: the next refusal tries again.
                self._spec = replace(self._spec, permission_mode="auto")
                log.warning("claude_code: leaving auto mode failed: %s", exc)


#: Edits files; the Bot that started the run is asked about most commands.
ASKING = "acceptEdits"


def unchecked_mode(machine: Machine) -> str:
    """The mode of a run that may write where nothing checks its commands. The
    CLI does not skip permissions for root."""
    return ASKING if _as_root(machine) else "bypassPermissions"


class ClaudeCodeWorker(Worker):
    name = "claude_code"

    def __init__(self, context: PluginContext | None = None) -> None:
        super().__init__(context)
        #: Machine, folder and model of runs nothing checked: the next one
        #: need not find out again.
        self._unchecked: set[tuple[str, str, str]] = set()

    def setting(self, key: str) -> str:
        value = self.context.settings.get(key)
        return str(value) if value not in (None, "") else DEFAULTS.get(key, "")

    def models(self) -> Sequence[ModelInfo]:
        return self._with_configured(
            [ModelInfo(alias, name, CLI_EFFORTS, provider="anthropic") for alias, name in ALIASES]
        )

    def _with_configured(self, listed: Sequence[ModelInfo]) -> tuple[ModelInfo, ...]:
        """``listed`` with the configured model as the default; one the CLI
        does not list (a relay's own, with base_url set) comes first."""
        configured = self.setting("model")
        if not configured:
            return tuple(listed)
        if configured in {m.id for m in listed}:
            return tuple(replace(m, default=m.id == configured) for m in listed)
        return (ModelInfo(configured, configured, CLI_EFFORTS, True, "relay"), *listed)

    async def listed_models(self, machine: Machine, env: dict[str, str]) -> Sequence[ModelInfo]:
        """The models the CLI on ``machine`` offers this login, the one it
        uses by itself as the default (no model call); none when it does not
        answer."""
        answers: dict[str, dict[str, Any]] = {}

        def complete(message: dict[str, Any]) -> bool:
            if message.get("type") == "control_response":
                reply = message.get("response") or {}
                answers[str(reply.get("request_id"))] = reply.get("response") or {}
            return len(answers) == 2

        await ask_engine(
            machine,
            [
                *self.command(),
                "-p",
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--verbose",
                "--no-session-persistence",
            ],
            [
                {"type": "control_request", "request_id": name, "request": {"subtype": subtype}}
                for name, subtype in (("models", "initialize"), ("settings", "get_settings"))
            ],
            complete,
            env=env,
        )
        rows = [m for m in answers.get("models", {}).get("models") or [] if isinstance(m, dict)]
        listed = [(m, info) for m in rows if (info := _model_info(m)) is not None]
        if not listed:
            return ()
        if self.setting("model"):
            return self._with_configured([info for _, info in listed])
        applied = answers.get("settings", {}).get("applied") or {}
        model, effort = str(applied.get("model") or ""), str(applied.get("effort") or "")
        if not model:
            return tuple(info for _, info in listed)
        default = next(
            (info.id for m, info in listed if model in (info.id, m.get("resolvedModel"))), ""
        )
        if not default:
            listed.insert(0, ({}, ModelInfo(model, model, CLI_EFFORTS, provider="anthropic")))
            default = model
        return tuple(
            replace(info, default=True, default_effort=effort if effort in info.effort else "")
            if info.id == default
            else info
            for _, info in listed
        )

    async def _key(self) -> tuple[str, str]:
        """The auth secret in use, name and value; empty when none is filled in."""
        for name in AUTH_SECRETS:
            value = await self.context.secret(name) if self.context.secrets else ""
            if value:
                return name, value
        return "", ""

    async def config_dir(self, machine: Machine) -> str:
        """The folder the CLI has its login, settings and transcripts in."""
        folder = self.setting("config_dir")
        # An address without a key must not get the owner's login sent to it.
        if not folder and (self.setting("base_url") or (await self._key())[0]):
            folder = OWN_DIR
        return home_path(machine, folder or machine.info.claude_config_dir or OWNER_DIR)

    async def environment(self, machine: Machine, folder: str = "") -> dict[str, str]:
        """What is laid over the daemon environment for a run, one that began
        in ``folder`` when that is given."""
        env: dict[str, str] = {}
        chosen = (await self.config_dir(machine)).rstrip("/")
        folder = folder or chosen
        # Naming the default folder is not the same as naming none: the CLI
        # then looks elsewhere for .claude.json and the macOS keychain entry.
        if folder != home_path(machine, OWNER_DIR):
            env["CLAUDE_CONFIG_DIR"] = folder
        name, value = await self._key()
        if name:
            env[name] = value
        if self.setting("base_url") and (name or folder == chosen):
            env["ANTHROPIC_BASE_URL"] = self.setting("base_url")
        env["PRAKTA_KEEP"] = " ".join(sorted(env))
        return env

    def command(self) -> list[str]:
        return ["sh", "-c", SCRUB, "prakta-claude", *shlex.split(self.setting("command"))]

    def extra_args(self) -> list[str]:
        args: list[str] = []
        for path in self.setting("plugin_dirs").splitlines():
            if path.strip():
                args += ["--plugin-dir", path.strip()]
        return args

    def install_argv(self, machine: Machine, *, upgrade: bool = False) -> list[str]:
        # Login shell so nvm/homebrew node is on PATH under the systemd daemon.
        return ["sh", "-lc", "npm install -g @anthropic-ai/claude-code@latest"]

    async def check(self, machine: Machine) -> CheckResult:
        env = await self.environment(machine)
        version = await capture(machine, [*self.command(), "--version"], env=env)
        if version.code != 0:
            said = (version.stderr or version.stdout).strip()
            missing = version.code == 127 or not said
            return CheckResult(installed=False, detail="没有找到 claude 命令" if missing else said)
        status = await capture(
            machine, [*self.command(), "auth", "status", "--json"], cwd=NEUTRAL_CWD, env=env
        )
        try:
            auth = json.loads(status.stdout)
        except ValueError:
            auth = {}
        logged_in = bool(auth.get("loggedIn"))
        confines = await capture(machine, ["sh", "-c", CLOSED_TO_WRITES], cwd=NEUTRAL_CWD)
        if (await self._key())[0]:
            detail = "使用填写的 API Key" if logged_in else "填写的 API Key 没有生效"
        elif logged_in:
            detail = "使用这台机器上的登录"
        else:
            detail = "没有登录：在这台机器上运行 claude auth login，或填写 API Key"
        if confines.code != 0:
            detail += "。沙箱不能启动（需要 bubblewrap 和 socat）：只读的 Worker 不能运行脚本和测试"
        return CheckResult(
            installed=True,
            version=version.stdout.strip().split(" ")[0],
            logged_in=logged_in,
            detail=detail,
            models=tuple(await self.listed_models(machine, env)),
            extra={"account": str(auth.get("email") or "")},
        )

    async def found(self, machine: Machine) -> Sequence[TerminalSession]:
        root = home_path(machine, machine.info.claude_config_dir or "~/.claude")
        sessions_dir = f"{root.rstrip('/')}/sessions"
        if not await machine.exists(sessions_dir):
            return []
        found: list[TerminalSession] = []
        for entry in await machine.list_dir(sessions_dir):
            if entry.is_dir or not entry.name.endswith(".json"):
                continue
            try:
                data = json.loads(await machine.read_file(entry.path))
            except (OSError, ValueError):
                continue  # the session ended while we read
            if not isinstance(data, dict) or not data.get("sessionId"):
                continue
            # Driven by a program, as Prakta's own runs in this folder are.
            if str(data.get("entrypoint") or "").startswith("sdk"):
                continue
            found.append(
                TerminalSession(
                    run_id=str(data["sessionId"]),
                    machine_id=machine.id,
                    cwd=str(data.get("cwd") or ""),
                    started_at=_iso(data.get("startedAt")),
                    status=str(data.get("status") or ""),
                    name=str(data.get("name") or ""),
                    extra={
                        "pid": data.get("pid"),
                        "version": data.get("version"),
                        "entrypoint": data.get("entrypoint"),
                        "kind": data.get("kind"),
                    },
                )
            )
        return found

    async def spec(
        self,
        machine: Machine,
        where: str,
        prompt: str,
        *,
        model: str,
        effort: str | None,
        read_only: bool,
        resume: str | None,
    ) -> StreamSpec:
        extra = self.extra_args()
        shared = await install_skill_plugin(
            machine,
            self.context.skill_dirs(),
            f"{home_path(machine, OWN_DIR)}/prakta-skills",
            exclude=SERVER_ONLY_SKILLS,
        )
        if shared:
            extra += ["--plugin-dir", shared]
        folder = (await self.config_dir(machine)).rstrip("/")
        wanted = model or self.setting("model")
        mode, confined = "auto", None
        if read_only:
            mode, confined = "default", await self.confinement(machine, where)
            prompted = CONFINED_PROMPT if confined else READ_ONLY_PROMPT
            extra += ["--append-system-prompt", prompted]
        elif (machine.id, folder, wanted) in self._unchecked:
            mode = unchecked_mode(machine)
        extra = with_settings(
            with_tools(self._with_bypass(machine, extra, read_only), read_only=read_only),
            confined=confined,
        )
        return StreamSpec(
            argv=self.command(),
            cwd=where,
            env=await self.environment(machine),
            prompt=await self._deliverable(machine, prompt),
            session_id=resume or "",
            resume=bool(resume),
            model=wanted,
            effort=effort or self.setting("effort"),
            permission_mode=mode,
            read_only=read_only,
            extra_args=extra,
            keep={FOLDER: folder},
        )

    async def confinement(self, machine: Machine, where: str) -> dict[str, Any] | None:
        """The sandbox of a read-only run in ``where``; none where it would
        not start."""
        found = await capture(machine, ["sh", "-c", CLOSED_TO_WRITES], cwd=where)
        if found.code != 0:
            return None
        return sandbox(list(dict.fromkeys(found.stdout.splitlines())))

    @staticmethod
    def _with_bypass(machine: Machine, extra: Sequence[str], read_only: bool) -> list[str]:
        kept = [arg for arg in extra if arg != ALLOW_BYPASS]
        return kept if read_only or _as_root(machine) else [*kept, ALLOW_BYPASS]

    async def _deliverable(self, machine: Machine, prompt: str) -> str:
        if len(prompt) <= LONG_PROMPT:
            return prompt
        path = f"{home_path(machine, OWN_DIR)}/prompts/{uuid.uuid4().hex}.md"
        await machine.write_file(path, prompt)
        return f"Your task is in the file {path}. Read all of it first, then do it."

    def client(self, machine: Machine) -> StreamJsonClient:
        async def final_usage(client: StreamJsonClient) -> Usage | None:
            return await self.session_cost(machine, client)

        def unchecked(spec: StreamSpec) -> None:
            self._unchecked.add((machine.id, spec.keep[FOLDER], spec.model))

        return ClaudeRun(machine, final_usage=final_usage, unchecked=unchecked)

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
        spec = await self.spec(
            machine,
            where,
            prompt,
            model=model,
            effort=effort,
            read_only=read_only,
            resume=resume,
        )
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
            raise ValueError("an owner terminal session is view-only; read its transcript")
        launch = dict(state.get("launch") or {})
        replayed = [str(a) for a in launch.get("extra_args") or []]
        # Read-only runs were once in plan mode.
        read_only = bool(launch.get("read_only")) or launch.get("permission_mode") == "plan"
        extra = with_settings(
            with_tools(self._with_bypass(machine, replayed, read_only), read_only=read_only)
        )
        # Its transcript is where it began, whatever was filled in since. Runs
        # from before that was kept were in Prakta's own folder.
        folder = (launch.get("keep") or {}).get(FOLDER) or home_path(
            machine, self.setting("config_dir") or OWN_DIR
        ).rstrip("/")
        spec = StreamSpec(
            argv=self.command(),
            cwd=str(launch.get("cwd") or ""),
            env=await self.environment(machine, folder),
            model=str(launch.get("model") or ""),
            effort=str(launch.get("effort") or ""),
            permission_mode="default"
            if read_only
            else str(launch.get("permission_mode") or "auto"),
            read_only=read_only,
            extra_args=extra,
            keep={FOLDER: folder},
        )
        client = self.client(machine)
        await client.attach(spec, state, after_line)
        return client

    async def session_cost(self, machine: Machine, client: StreamJsonClient) -> Usage | None:
        """Session-cumulative usage from the transcript's last ``cost-state``."""
        spec = client._spec
        if spec is None or not client.session_id:
            return None
        path = (
            f"{spec.keep[FOLDER]}/projects/{project_dir_name(spec.cwd)}/{client.session_id}.jsonl"
        )
        if not await machine.exists(path):
            return None
        cost: dict[str, Any] | None = None
        for line in (await machine.read_file(path)).splitlines():
            if '"cost-state"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("type") == "cost-state":
                cost = entry
        if cost is None:
            return None
        usage = cost.get("modelUsage") or (cost.get("costState") or {}).get("modelUsage") or {}
        totals = {"in": 0, "out": 0, "read": 0, "write": 0}
        for numbers in usage.values():
            totals["in"] += int(numbers.get("inputTokens") or 0)
            totals["out"] += int(numbers.get("outputTokens") or 0)
            totals["read"] += int(numbers.get("cacheReadInputTokens") or 0)
            totals["write"] += int(numbers.get("cacheCreationInputTokens") or 0)
        return Usage(
            input_tokens=totals["in"],
            output_tokens=totals["out"],
            cache_read_tokens=totals["read"],
            cache_write_tokens=totals["write"],
            model=next(iter(usage)) if len(usage) == 1 else "",
            cumulative=True,
        )


def _model_info(listed: Mapping[str, Any]) -> ModelInfo | None:
    """One entry of the CLI's own list. Its description reads
    ``Opus 5.6 · For complex work · $4/$20 per Mtok``: the versioned name,
    what it is for, the price."""
    alias = str(listed.get("value") or "")
    # "default" repeats another entry under a name that says nothing.
    if not alias or alias == "default":
        return None
    parts = [p.strip() for p in str(listed.get("description") or "").split(" · ")]
    named = len(parts) > 1
    efforts = tuple(e for e in EFFORTS if e in (listed.get("supportedEffortLevels") or ()))
    return ModelInfo(
        id=alias,
        name=parts[0] if named else str(listed.get("displayName") or alias),
        effort=efforts if listed.get("supportsEffort", bool(efforts)) else (),
        provider="anthropic",
        description=" · ".join(parts[1:]) if named else parts[0],
    )


def _iso(value: Any) -> str:
    if isinstance(value, int | float) and value > 0:
        seconds = value / 1000 if value > 10**11 else value
        return datetime.fromtimestamp(seconds, UTC).isoformat()
    return str(value) if isinstance(value, str) else ""
