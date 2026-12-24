# ruff: noqa: RUF001
"""Codex as a Prakta worker (Decisions 16, 18, 19, 21).

Driven through ``codex app-server`` (JSON-RPC; ``turn/steer`` for mid-turn
input, approvals and ``request_user_input`` as server requests). A run uses
the owner's ``CODEX_HOME`` and ``HOME`` on that machine, with the login and
settings in them.

With a login filled in it uses Prakta's own ``CODEX_HOME`` (:data:`OWN_HOME`)
with ``TMPDIR`` inside it, so ``CODEX_HOME`` is never under ``$TMPDIR`` (codex
then refuses to install its sandbox helper and every sandboxed command
fails), and a clean ``HOME`` inside it so the owner's ``~/.agents/skills`` is
not read. That ``HOME`` links back to the owner's git identity, ssh keys and
``gh`` login so the worker can commit, push and open pull requests. Inherited
``CODEX_*`` variables other than ``CODEX_HOME`` are always unset.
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
    "approval_policy": "on-request",
    "features": "default_mode_request_user_input",
}
#: The CODEX_HOME Prakta keeps, for runs with a login filled in. The skills it
#: shares are written below it for every run, never into the owner's folder.
OWN_HOME = "~/.prakta/workers/codex"
#: Where codex looks when no home is named.
OWNER_HOME = "~/.codex"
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

    async def described(
        self, machine: Machine, env: dict[str, str]
    ) -> tuple[Sequence[ModelInfo], dict[str, Any]]:
        """What codex on ``machine`` says of itself, without a model call: the
        models it offers this login, the one it uses by itself as the default,
        and its account (``account/read``). Empty when it does not answer."""
        answers: dict[int, dict[str, Any]] = {}

        def complete(message: dict[str, Any]) -> bool:
            if "method" not in message and message.get("id") in (2, 3, 4):
                answers[message["id"]] = message.get("result") or {}
            return len(answers) == 3

        await ask_engine(
            machine,
            [*self.base_command(), "app-server"],
            [
                {"id": 1, "method": "initialize", "params": {"clientInfo": CLIENT_INFO}},
                {"method": "initialized", "params": {}},
                {"id": 2, "method": "model/list", "params": {}},
                {"id": 3, "method": "config/read", "params": {"cwd": NEUTRAL_CWD}},
                {"id": 4, "method": "account/read", "params": {}},
            ],
            complete,
            env=env,
        )
        rows = answers.get(2, {}).get("data") or []
        listed = [_model_info(m) for m in rows if isinstance(m, dict) and m.get("id")]
        config = answers.get(3, {}).get("config") or {}
        model = self.setting("model") or str(config.get("model") or "")
        if listed and model:
            if model not in {m.id for m in listed}:
                listed.insert(0, ModelInfo(model, model, CLI_EFFORTS, provider="openai"))
            listed = [replace(m, default=m.id == model) for m in listed]
        effort = str(config.get("model_reasoning_effort") or "")
        listed = [
            replace(m, default_effort=effort) if m.default and effort in m.effort else m
            for m in listed
        ]
        return listed, answers.get(4, {})

    async def own_home(self, machine: Machine) -> str:
        """The CODEX_HOME Prakta keeps for its runs; empty when they use the
        owner's, which they do until a login or another folder is filled in.
        Nothing is written into the owner's, also when it is named."""
        home = self.setting("home")
        if not home and self.context.secrets is not None:
            for key in (KEY_SECRET, AUTH_JSON_SECRET):
                if (await self.context.secret(key)).strip():
                    home = OWN_HOME
        return self._not_the_owners(machine, home)

    def _not_the_owners(self, machine: Machine, home: str) -> str:
        home = home_path(machine, home).rstrip("/")
        return "" if home == home_path(machine, OWNER_HOME) else home

    async def environment(self, machine: Machine, codex_home: str) -> dict[str, str]:
        """What is laid over the daemon environment for a run in
        ``codex_home``, an :meth:`own_home`."""
        env = (
            {
                "CODEX_HOME": codex_home,
                "HOME": f"{codex_home}/home",
                "TMPDIR": f"{codex_home}/tmp",
            }
            if codex_home
            else {}
        )
        if self.context.secrets is not None:
            key = await self.context.secret(KEY_SECRET)
            if key:
                env["OPENAI_API_KEY"] = key
                env["CODEX_API_KEY"] = key
        env["PRAKTA_KEEP"] = " ".join(sorted({*env, "CODEX_HOME"}))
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
        codex_home = await self.own_home(machine)
        env = await self.environment(machine, codex_home)
        base = self.base_command()
        version = await capture(machine, [*base, "--version"], env=env)
        if version.code != 0:
            said = (version.stderr or version.stdout).strip()
            missing = version.code == 127 or not said
            return CheckResult(installed=False, detail="没有找到 codex 命令" if missing else said)
        if codex_home:
            await self._provision_auth(machine, codex_home)
        status = await capture(machine, [*base, "login", "status"], cwd=NEUTRAL_CWD, env=env)
        models, about = await self.described(machine, env)
        account = about.get("account") or {}
        logged_in = (
            status.code == 0
            or "OPENAI_API_KEY" in env
            or bool(account)
            # A model provider of the owner's own, with its key in config.toml.
            or about.get("requiresOpenaiAuth") is False
        )
        if not logged_in:
            detail = "没有登录：在这台机器上运行 codex login，或填写 API Key"
        else:
            detail = "使用 Prakta 中填写的登录" if codex_home else "使用这台机器上的登录"
        return CheckResult(
            installed=True,
            version=version.stdout.strip().split()[-1],
            logged_in=logged_in,
            detail=detail,
            models=tuple(models),
            extra={"account": str(account.get("email") or "")},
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
        home = await self.own_home(machine)
        return CodexSpec(
            argv=self.command(),
            cwd=where,
            env=await self.environment(machine, home),
            model=model or self.setting("model"),
            effort=effort or self.setting("effort"),
            sandbox="read-only" if read_only else "workspace-write",
            approval_policy=self.setting("approval_policy"),
            skill_roots=self.skill_roots(machine, home),
            home=home,
        )

    def skill_roots(self, machine: Machine, codex_home: str) -> tuple[str, ...]:
        """Where the skills Prakta shares are, when that is not codex's home."""
        return () if codex_home else (home_path(machine, f"{OWN_HOME}/prakta-skills"),)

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
        spec = await self.spec(machine, where, model=model, effort=effort, read_only=read_only)
        await self.prepare_home(machine, spec.home)
        await install_skills(
            machine,
            self.context.skill_dirs(),
            next(iter(spec.skill_roots), f"{spec.home}/skills"),
            exclude=SERVER_ONLY_SKILLS,
        )
        client = CodexClient(machine)
        await client.start(spec, prompt, thread_id=resume or "")
        return client

    async def prepare_home(self, machine: Machine, codex_home: str) -> None:
        if not codex_home:
            return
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
        # Its thread is where it began, whatever was filled in since. Runs from
        # before that was kept were in Prakta's own home.
        home = launch.get("home")
        if home is None:
            home = self._not_the_owners(machine, self.setting("home") or OWN_HOME)
        await self.prepare_home(machine, home)
        spec = CodexSpec(
            argv=self.command(),
            cwd=str(launch.get("cwd") or ""),
            env=await self.environment(machine, home),
            model=str(launch.get("model") or ""),
            effort=str(launch.get("effort") or ""),
            sandbox=str(launch.get("sandbox") or "workspace-write"),
            approval_policy=str(launch.get("approval_policy") or self.setting("approval_policy")),
            skill_roots=self.skill_roots(machine, home),
            home=home,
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
