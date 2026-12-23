"""The noeta CLI as a Prakta worker (Decisions 16-18, 21).

noeta's headless mode speaks Claude Code's stream-json protocol, so this
worker drives it with the shared :class:`prakta_sdk.StreamJsonClient`
(``dialect="noeta"``: queued mid-turn messages, 32-hex session ids). The
permission mode is always explicit because noeta defaults to
``bypassPermissions``; read-only runs use ``plan`` and are never offered the
file-editing tools or ``ExitPlanMode``.
"""

from __future__ import annotations

import dataclasses
import json
import shlex
from collections.abc import Mapping, Sequence
from typing import Any

from prakta_sdk import (
    SERVER_ONLY_SKILLS,
    CheckResult,
    Machine,
    ModelInfo,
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
    "command": "noeta",
    "home": "~/.prakta/workers/noeta",
    "permission_mode": "auto",
    "provider": "",
    "base_url": "",
    "plugin_dirs": "",
}

#: The daemon may itself run inside a Claude Code session; inherited
#: CLAUDE*/ANTHROPIC_* credentials would redirect or authenticate the noeta
#: worker. Unset them except the ones Prakta explicitly sets (PRAKTA_KEEP).
SCRUB = (
    "for v in $(env | awk -F= '/^(CLAUDE|ANTHROPIC_)[A-Za-z0-9_]*=/{print $1}'); do "
    'case " $PRAKTA_KEEP " in *" $v "*) ;; *) unset "$v" ;; esac; done; '
    'unset PRAKTA_KEEP; exec "$@"'
)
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


#: Tools a read-only run is never offered. Plan mode alone is not enough: an
#: approved ExitPlanMode leaves it, and the starting agent answers that ask.
READ_ONLY_DISALLOWED = ("Edit", "Write", "MultiEdit", "NotebookEdit", "ExitPlanMode")


def read_only_args() -> list[str]:
    return ["--disallowedTools", ",".join(READ_ONLY_DISALLOWED)]


def with_deny_settings(extra_args: Sequence[str]) -> list[str]:
    """Append the current inline deny-settings pair, replacing an older one.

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
        json.dumps({"permissions": {"deny": list(DENY_RULES)}}),
    ]


class NoetaWorker(Worker):
    name = "noeta"

    def setting(self, key: str) -> str:
        value = self.context.settings.get(key)
        return str(value) if value not in (None, "") else DEFAULTS.get(key, "")

    def models(self) -> Sequence[ModelInfo]:
        model = self.setting("model")
        return (ModelInfo(model, model, EFFORTS, default=True),) if model else ()

    def home(self, machine: Machine) -> str:
        return home_path(machine, self.setting("home"))

    async def environment(self, machine: Machine) -> dict[str, str]:
        home = self.home(machine)
        env = {"NOETA_HOME": home, "NOETA_STORE": f"sqlite:///{home}/tasks.db"}
        if self.context.secrets is not None:
            key = await self.context.secret("NOETA_API_KEY")
            if key:
                env["NOETA_API_KEY"] = key
        env["PRAKTA_KEEP"] = " ".join(sorted(env))
        return env

    def command(self) -> list[str]:
        return ["sh", "-c", SCRUB, "prakta-noeta", *shlex.split(self.setting("command"))]

    def extra_args(self) -> list[str]:
        args: list[str] = []
        if self.setting("provider"):
            args += ["--provider", self.setting("provider")]
        if self.setting("base_url"):
            args += ["--base-url", self.setting("base_url")]
        for path in self.setting("plugin_dirs").splitlines():
            if path.strip():
                args += ["--plugin-dir", path.strip()]
        return args

    async def check(self, machine: Machine) -> CheckResult:
        version = await capture(
            machine, [*self.command(), "--version"], env=await self.environment(machine)
        )
        if version.code != 0:
            detail = (version.stderr or version.stdout).strip()
            return CheckResult(installed=False, detail=detail or "noeta not found")
        text = version.stdout.strip()
        return CheckResult(
            installed=True,
            version=text.split()[0] if text else "",
            # noeta reports a missing key only when a run starts.
            logged_in=True,
            models=tuple(self.models()),
        )

    async def found(self, machine: Machine) -> Sequence[TerminalSession]:
        return []  # noeta keeps sessions in SQLite with no live-process registry

    def spec(
        self,
        where: str,
        prompt: str,
        env: Mapping[str, str],
        *,
        model: str,
        effort: str | None,
        read_only: bool,
        resume: str | None,
    ) -> StreamSpec:
        return StreamSpec(
            argv=self.command(),
            cwd=where,
            env=env,
            prompt=prompt,
            session_id=resume or "",
            resume=bool(resume),
            model=model or self.setting("model"),
            effort=effort or self.setting("effort"),
            permission_mode="plan" if read_only else self.setting("permission_mode"),
            extra_args=with_deny_settings(
                [*self.extra_args(), *(read_only_args() if read_only else [])]
            ),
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
        client = StreamJsonClient(machine, dialect="noeta")
        spec = self.spec(
            where,
            prompt,
            await self.environment(machine),
            model=model,
            effort=effort,
            read_only=read_only,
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
        if launch.get("permission_mode") == "plan" and "--disallowedTools" not in replayed:
            replayed += read_only_args()
        extra = with_deny_settings(replayed)
        spec = StreamSpec(
            argv=self.command(),
            cwd=str(launch.get("cwd") or ""),
            env=await self.environment(machine),
            model=str(launch.get("model") or ""),
            effort=str(launch.get("effort") or ""),
            permission_mode=str(launch.get("permission_mode") or self.setting("permission_mode")),
            extra_args=extra,
        )
        client = StreamJsonClient(machine, dialect="noeta")
        await client.attach(spec, state, after_line)
        return client
