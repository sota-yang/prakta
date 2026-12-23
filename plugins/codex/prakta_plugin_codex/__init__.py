"""Codex as a Prakta worker (Decisions 16, 18, 19, 21).

Driven through ``codex app-server`` (JSON-RPC; ``turn/steer`` for mid-turn
input, approvals and ``request_user_input`` as server requests). Each run
uses Prakta's own ``CODEX_HOME`` with ``TMPDIR`` inside it, so ``CODEX_HOME``
is never under ``$TMPDIR`` (codex then refuses to install its sandbox helper
and every sandboxed command fails), and a clean ``HOME`` inside it so the
owner's ``~/.agents/skills`` is not read. That ``HOME`` links back to the
owner's git identity, ssh keys and ``gh`` login so the worker can commit,
push and open pull requests. Inherited ``CODEX_*`` variables are unset
except the ones set here.
"""

from __future__ import annotations

import contextlib
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from prakta_sdk import (
    EFFORTS,
    NEUTRAL_CWD,
    SERVER_ONLY_SKILLS,
    CheckResult,
    Machine,
    ModelInfo,
    Run,
    TerminalSession,
    Worker,
    ask_engine,
    capture,
    home_path,
    install_skills,
)

from .client import CLIENT_INFO, CodexClient, CodexSpec

DEFAULTS: dict[str, str] = {
    "command": "codex",
    "home": "~/.prakta/workers/codex",
    "approval_policy": "on-request",
    "features": "default_mode_request_user_input",
}
#: Efforts assumed for a configured model codex has not described.
CLI_EFFORTS = ("minimal", "low", "medium", "high", "xhigh")
#: API-key secrets, laid over the environment under both names codex reads.
KEY_SECRET = "OPENAI_API_KEY"
AUTH_JSON_SECRET = "CODEX_AUTH_JSON"
#: What the clean HOME links to in the owner's home. The links are read-only
#: to the worker's commands: the workspace-write sandbox checks the real path.
HOME_LINKS = (".gitconfig", ".config/git", ".git-credentials", ".ssh", ".config/gh")
#: Links each existing ``$1/<path>`` as ``$2/<path>`` unless a real file is there.
LINK_HOME = (
    'src=$1; dst=$2; shift 2; for p in "$@"; do '
    '[ -e "$src/$p" ] || continue; '
    '[ -e "$dst/$p" ] && [ ! -L "$dst/$p" ] && continue; '
    'mkdir -p "$(dirname "$dst/$p")" && ln -sfn "$src/$p" "$dst/$p"; done'
)
#: Unsets every inherited CODEX_* variable except those named in PRAKTA_KEEP
#: (the ones this worker sets), then runs the command.
SCRUB = (
    "for v in $(env | awk -F= '/^CODEX_[A-Za-z0-9_]*=/{print $1}'); do "
    'case " $PRAKTA_KEEP " in *" $v "*) ;; *) unset "$v" ;; esac; done; '
    'unset PRAKTA_KEEP; exec "$@"'
)

__all__ = ["CodexClient", "CodexSpec", "CodexWorker"]


class CodexWorker(Worker):
    name = "codex"

    def setting(self, key: str) -> str:
        value = self.context.settings.get(key)
        return str(value) if value not in (None, "") else DEFAULTS.get(key, "")

    def models(self) -> Sequence[ModelInfo]:
        model = self.setting("model")
        if not model:
            return ()
        return (ModelInfo(model, model, CLI_EFFORTS, default=True, provider="openai"),)

    async def listed_models(self, machine: Machine, env: dict[str, str]) -> Sequence[ModelInfo]:
        """The models codex on ``machine`` offers this login (its app-server's
        ``model/list``, no model call), with the configured one as default;
        none when it does not answer."""
        reply = await ask_engine(
            machine,
            [*self.base_command(), "app-server"],
            [
                {"id": 1, "method": "initialize", "params": {"clientInfo": CLIENT_INFO}},
                {"method": "initialized", "params": {}},
                {"id": 2, "method": "model/list", "params": {}},
            ],
            lambda m: m.get("id") == 2 and "method" not in m,
            env=env,
        )
        rows = ((reply or {}).get("result") or {}).get("data") or []
        listed = [_model_info(m) for m in rows if isinstance(m, dict) and m.get("id")]
        configured = self.setting("model")
        if not listed or not configured:
            return listed
        if configured in {m.id for m in listed}:
            return [replace(m, default=m.id == configured) for m in listed]
        return [*self.models(), *(replace(m, default=False) for m in listed)]

    def codex_home(self, machine: Machine) -> str:
        return home_path(machine, self.setting("home"))

    async def environment(self, machine: Machine) -> dict[str, str]:
        codex_home = self.codex_home(machine)
        env = {
            "CODEX_HOME": codex_home,
            "HOME": f"{codex_home}/home",
            "TMPDIR": f"{codex_home}/tmp",
        }
        if self.context.secrets is not None:
            key = await self.context.secret(KEY_SECRET)
            if key:
                env["OPENAI_API_KEY"] = key
                env["CODEX_API_KEY"] = key
        env["PRAKTA_KEEP"] = " ".join(sorted(env))
        return env

    def base_command(self) -> list[str]:
        return ["sh", "-c", SCRUB, "prakta-codex", *shlex.split(self.setting("command"))]

    def command(self) -> list[str]:
        argv = [*self.base_command(), "app-server"]
        for feature in self.setting("features").split():
            argv += ["--enable", feature]
        return argv

    def install_argv(self, machine: Machine, *, upgrade: bool = False) -> list[str]:
        # Login shell so nvm/homebrew node is on PATH under the systemd daemon.
        return ["sh", "-lc", "npm install -g @openai/codex@latest"]

    async def check(self, machine: Machine) -> CheckResult:
        env = await self.environment(machine)
        base = self.base_command()
        version = await capture(machine, [*base, "--version"], env=env)
        if version.code != 0:
            detail = (version.stderr or version.stdout).strip()
            return CheckResult(installed=False, detail=detail or "codex not found")
        status = await capture(machine, [*base, "login", "status"], cwd=NEUTRAL_CWD, env=env)
        text = (status.stdout + "\n" + status.stderr).strip()
        return CheckResult(
            installed=True,
            version=version.stdout.strip().split()[-1],
            logged_in=status.code == 0 or "OPENAI_API_KEY" in env,
            detail=text.splitlines()[0] if text else "",
            models=tuple(await self.listed_models(machine, env)),
        )

    async def found(self, machine: Machine) -> Sequence[TerminalSession]:
        return []  # codex has no live-session registry to discover

    async def spec(
        self,
        machine: Machine,
        where: str,
        *,
        model: str,
        effort: str | None,
        read_only: bool,
    ) -> CodexSpec:
        return CodexSpec(
            argv=self.command(),
            cwd=where,
            env=await self.environment(machine),
            model=model or self.setting("model"),
            effort=effort or self.setting("effort"),
            sandbox="read-only" if read_only else "workspace-write",
            approval_policy=self.setting("approval_policy"),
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
        await self.prepare_home(machine)
        await install_skills(
            machine,
            self.context.skill_dirs(),
            f"{self.codex_home(machine)}/skills",
            exclude=SERVER_ONLY_SKILLS,
        )
        client = CodexClient(machine)
        spec = await self.spec(machine, where, model=model, effort=effort, read_only=read_only)
        await client.start(spec, prompt, thread_id=resume or "")
        return client

    async def prepare_home(self, machine: Machine) -> None:
        codex_home = self.codex_home(machine)
        for directory in ("home", "tmp"):
            await machine.write_file(f"{codex_home}/{directory}/.keep", "")
        await self._provision_auth(machine, codex_home)
        home = home_path(machine, "~")
        if home and home != "~":
            argv = ["sh", "-c", LINK_HOME, "prakta-link", home, f"{codex_home}/home", *HOME_LINKS]
            await capture(machine, argv)

    async def _provision_auth(self, machine: Machine, codex_home: str) -> None:
        """Write a stored ``codex login`` auth.json into the isolated CODEX_HOME.

        API-key mode needs no file; the JSON login mode (ChatGPT subscription)
        is transferred here so login does not have to be repeated per machine.
        """
        if self.context.secrets is None:
            return
        auth_json = await self.context.secret(AUTH_JSON_SECRET)
        if not auth_json or not auth_json.strip():
            return
        path = f"{codex_home}/auth.json"
        await machine.write_file(path, auth_json)
        with contextlib.suppress(Exception):
            await capture(machine, ["chmod", "600", path])

    async def attach(
        self,
        machine: Machine,
        run_id: str,
        after_line: int = 0,
        *,
        state: Mapping[str, Any] | None = None,
    ) -> Run:
        if state is None:
            raise ValueError("codex has no owner terminal sessions to attach")
        launch = dict(state.get("launch") or {})
        await self.prepare_home(machine)
        spec = CodexSpec(
            argv=self.command(),
            cwd=str(launch.get("cwd") or ""),
            env=await self.environment(machine),
            model=str(launch.get("model") or ""),
            effort=str(launch.get("effort") or ""),
            sandbox=str(launch.get("sandbox") or "workspace-write"),
            approval_policy=str(launch.get("approval_policy") or self.setting("approval_policy")),
        )
        client = CodexClient(machine)
        await client.attach(spec, state, after_line)
        return client


def _model_info(listed: Mapping[str, Any]) -> ModelInfo:
    supported = {
        str(e.get("reasoningEffort"))
        for e in listed.get("supportedReasoningEfforts") or ()
        if isinstance(e, dict)
    }
    return ModelInfo(
        id=str(listed["id"]),
        name=str(listed.get("displayName") or listed["id"]),
        effort=tuple(e for e in EFFORTS if e in supported),
        default=bool(listed.get("isDefault")),
        provider="openai",
        description=str(listed.get("description") or ""),
        default_effort=str(listed.get("defaultReasoningEffort") or ""),
    )
