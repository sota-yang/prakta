"""Claude Code as a Prakta worker (Decisions 16-21).

Runs ``claude -p`` in stream-json mode through the shared
:class:`prakta_sdk.StreamJsonClient`, always with ``--permission-prompt-tool
stdio`` (without it every prompt is silently denied) and ``--permission-mode
auto`` (``plan`` for read-only reviews). Each run uses Prakta's own config
dir (``CLAUDE_CONFIG_DIR``) and an environment scrubbed of the daemon's
``CLAUDE*``/``ANTHROPIC_*`` variables except the auth set here. Read-only
runs are also never offered the file-editing tools or ``ExitPlanMode``.
"""

from __future__ import annotations

import json
import re
import shlex
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from prakta_sdk import (
    EFFORTS,
    NEUTRAL_CWD,
    SERVER_ONLY_SKILLS,
    CheckResult,
    Machine,
    ModelInfo,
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
    "config_dir": "~/.prakta/workers/claude-code",
    "plugin_dirs": "",
    "base_url": "",
}
#: Auth secrets, in the order they are preferred.
AUTH_SECRETS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
#: Prompts longer than this go through a file the first message points at.
LONG_PROMPT = 100_000
#: What the CLI's ``--effort`` takes, for models it does not describe itself.
CLI_EFFORTS = ("low", "medium", "high", "xhigh", "max")
#: The CLI's model aliases (each follows the newest model of its family),
#: with the quick pick they serve; used until the CLI listed its own.
ALIASES = (
    ("fable", "Fable", ""),
    ("opus", "Opus", "deep"),
    ("sonnet", "Sonnet", "balanced"),
    ("haiku", "Haiku", "fast"),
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


#: Tools a read-only run is never offered. Plan mode alone is not enough: an
#: approved ExitPlanMode leaves it, and the starting agent answers that ask.
READ_ONLY_DISALLOWED = ("Edit", "Write", "MultiEdit", "NotebookEdit", "ExitPlanMode")


def read_only_args() -> list[str]:
    return ["--disallowedTools", ",".join(READ_ONLY_DISALLOWED)]


def deny_settings_args() -> list[str]:
    """Inline ``--settings`` JSON enforcing :data:`DENY_RULES`."""
    return ["--settings", json.dumps({"permissions": {"deny": list(DENY_RULES)}})]


def with_deny_settings(extra_args: Sequence[str]) -> list[str]:
    """Replay ``extra_args`` with exactly one current deny-settings pair.

    Attach rebuilds args from persisted launch state, which may predate the
    rules or already carry an older copy; the current rules always win.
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
    return [*kept, *deny_settings_args()]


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


class ClaudeCodeWorker(Worker):
    name = "claude_code"

    def setting(self, key: str) -> str:
        value = self.context.settings.get(key)
        return str(value) if value not in (None, "") else DEFAULTS.get(key, "")

    def models(self) -> Sequence[ModelInfo]:
        return self._with_configured(
            [
                ModelInfo(alias, name, CLI_EFFORTS, provider="anthropic", tier=tier)
                for alias, name, tier in ALIASES
            ]
        )

    def _with_configured(self, listed: Sequence[ModelInfo]) -> tuple[ModelInfo, ...]:
        """``listed`` with the configured model as the default; one the CLI
        does not list (a relay's own, with base_url set) comes first."""
        configured = self.setting("model") or "sonnet"
        if configured in {m.id for m in listed}:
            return tuple(replace(m, default=m.id == configured) for m in listed)
        return (ModelInfo(configured, configured, CLI_EFFORTS, True, "relay"), *listed)

    async def listed_models(self, machine: Machine, env: dict[str, str]) -> Sequence[ModelInfo]:
        """The models the CLI on ``machine`` offers this login, from its
        ``initialize`` reply (no model call); none when it does not answer."""
        reply = await ask_engine(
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
                {
                    "type": "control_request",
                    "request_id": "models",
                    "request": {"subtype": "initialize"},
                }
            ],
            lambda m: m.get("type") == "control_response",
            env=env,
        )
        answer = ((reply or {}).get("response") or {}).get("response") or {}
        models = [_model_info(m) for m in answer.get("models") or [] if isinstance(m, dict)]
        listed = [m for m in models if m is not None]
        return self._with_configured(listed) if listed else ()

    def config_dir(self, machine: Machine) -> str:
        return home_path(machine, self.setting("config_dir"))

    async def environment(self, machine: Machine) -> dict[str, str]:
        """What is laid over the daemon environment for a run."""
        env = {"CLAUDE_CONFIG_DIR": self.config_dir(machine)}
        for key in AUTH_SECRETS:
            value = await self.context.secret(key) if self.context.secrets else ""
            if value:
                env[key] = value
                break
        if self.setting("base_url"):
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
            detail = (version.stderr or version.stdout).strip()
            return CheckResult(installed=False, detail=detail or "claude not found")
        status = await capture(
            machine, [*self.command(), "auth", "status", "--json"], cwd=NEUTRAL_CWD, env=env
        )
        try:
            auth = json.loads(status.stdout)
        except ValueError:
            auth = {}
        return CheckResult(
            installed=True,
            version=version.stdout.strip().split(" ")[0],
            logged_in=bool(auth.get("loggedIn")),
            detail=str(auth.get("authMethod") or status.stderr.strip()),
            models=tuple(await self.listed_models(machine, env)),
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
            f"{self.config_dir(machine)}/prakta-skills",
            exclude=SERVER_ONLY_SKILLS,
        )
        if shared:
            extra += ["--plugin-dir", shared]
        if read_only:
            extra += read_only_args()
        extra = with_deny_settings(extra)
        return StreamSpec(
            argv=self.command(),
            cwd=where,
            env=await self.environment(machine),
            prompt=await self._deliverable(machine, prompt),
            session_id=resume or "",
            resume=bool(resume),
            # Without --model the CLI picks its own default, which a relay
            # may not serve.
            model=model or self.setting("model"),
            effort=effort or self.setting("effort"),
            permission_mode="plan" if read_only else "auto",
            extra_args=extra,
        )

    async def _deliverable(self, machine: Machine, prompt: str) -> str:
        if len(prompt) <= LONG_PROMPT:
            return prompt
        path = f"{self.config_dir(machine)}/prompts/{uuid.uuid4().hex}.md"
        await machine.write_file(path, prompt)
        return f"Your task is in the file {path}. Read all of it first, then do it."

    def client(self, machine: Machine) -> StreamJsonClient:
        async def final_usage(client: StreamJsonClient) -> Usage | None:
            return await self.session_cost(machine, client)

        return StreamJsonClient(machine, dialect="claude", final_usage=final_usage)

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
        if launch.get("permission_mode") == "plan" and "--disallowedTools" not in replayed:
            replayed += read_only_args()
        extra = with_deny_settings(replayed)
        spec = StreamSpec(
            argv=self.command(),
            cwd=str(launch.get("cwd") or ""),
            env=await self.environment(machine),
            model=str(launch.get("model") or ""),
            effort=str(launch.get("effort") or ""),
            permission_mode=str(launch.get("permission_mode") or "auto"),
            extra_args=extra,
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
            f"{self.config_dir(machine)}/projects/{project_dir_name(spec.cwd)}/"
            f"{client.session_id}.jsonl"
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
        tier=next((tier for known, _name, tier in ALIASES if known == alias), ""),
    )


def _iso(value: Any) -> str:
    if isinstance(value, int | float) and value > 0:
        seconds = value / 1000 if value > 10**11 else value
        return datetime.fromtimestamp(seconds, UTC).isoformat()
    return str(value) if isinstance(value, str) else ""
