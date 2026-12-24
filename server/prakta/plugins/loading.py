"""Importing a discovered plugin's contributions in the server process
(plugins are not isolated) and unloading a plugin directory again."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import inspect
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from noeta.core.channel import Channel as NoetaChannel

import prakta_sdk

from . import manifest as mf
from .discovery import Contribution, Found

#: Kinds whose contribution is instantiated once; extensions stay factories
#: because noeta builds one per agent.
_BASES: dict[str, type] = {
    "jobs": prakta_sdk.Job,
    "workers": prakta_sdk.Worker,
}


class LoadError(Exception):
    """A contribution could not be imported or made; the message says which."""


@dataclass(slots=True)
class Loaded:
    """A loaded plugin: kind -> contribution name -> object (an instance, for
    ``extensions`` a zero-argument factory, for what the manifest declares
    its ``run`` function)."""

    name: str
    items: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: The manifest's ``setup.check``.
    check: Any = None
    #: Account name -> its ``check`` and its ``sign_in``.
    accounts: dict[str, tuple[Any, Any]] = field(default_factory=dict)
    #: Where a directory plugin's code is; ``None`` for an installed package.
    root: Path | None = None

    def get(self, kind: str) -> dict[str, Any]:
        return self.items.get(kind, {})


def _resolve(module: Any, attr: str) -> Any:
    obj = module
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj


def _import(found: Found, item: Contribution) -> Any:
    if item.entry_point is not None:
        return item.entry_point.load()
    module_name, attr = item.target.split(":", 1)
    module = importlib.import_module(module_name)
    root = found.root.resolve() if found.root is not None else None
    origin = getattr(module, "__file__", None)
    if root is not None and (origin is None or not Path(origin).resolve().is_relative_to(root)):
        raise LoadError(
            f"module {module_name!r} resolves to {origin or 'a built-in module'}, "
            f"not to this plugin's directory; rename it"
        )
    return _resolve(module, attr)


def _accepts(cls: type, keyword: str) -> bool:
    try:
        parameters = inspect.signature(cls).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == keyword or p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters)


def _instance(kind: str, obj: Any, made: Made) -> Any:
    if not isinstance(obj, type):
        return obj
    if kind == "workers":
        return obj(made.context)
    if kind == "channels" and _accepts(obj, "data_dir"):
        return obj(data_dir=str(made.data_dir))
    return obj()


def _make(kind: str, obj: Any, made: Made) -> Any:
    if kind == "extensions":
        if callable(obj):
            return obj
        return lambda: obj
    if kind in mf.DECLARED:
        if not inspect.iscoroutinefunction(obj):
            raise LoadError("run does not name an async function")
        return obj
    instance = _instance(kind, obj, made)
    base = _BASES.get(kind)
    if base is not None and not isinstance(instance, base):
        raise LoadError(f"{type(instance).__name__} is not a prakta_sdk.{base.__name__}")
    if kind == "channels" and not isinstance(instance, (prakta_sdk.Channel, NoetaChannel)):
        raise LoadError(f"{type(instance).__name__} is neither a prakta_sdk nor a noeta Channel")
    return instance


def _function(found: Found, what: str, target: str) -> Any:
    try:
        made = _import(found, Contribution(kind="check", target=target))
    except LoadError:
        raise
    except Exception as exc:
        raise LoadError(f"{what} {target}: {type(exc).__name__}: {exc}") from exc
    if not inspect.iscoroutinefunction(made):
        raise LoadError(f"{what} {target} does not name an async function")
    return made


async def check_account(
    loaded: Loaded, account: str, context: prakta_sdk.PluginContext
) -> prakta_sdk.Check:
    result = await loaded.accounts[account][0](context)
    if not isinstance(result, prakta_sdk.Check):
        raise TypeError(f"accounts {account}: check returned {type(result).__name__}, not a Check")
    return result


async def _any_account(loaded: Loaded, context: prakta_sdk.PluginContext) -> prakta_sdk.Check:
    """One that is signed in is enough."""
    results = await asyncio.gather(
        *(check_account(loaded, account, context) for account in loaded.accounts),
        return_exceptions=True,
    )
    checks = [r for r in results if isinstance(r, prakta_sdk.Check)]
    if not checks:
        raise next(r for r in results if isinstance(r, BaseException))
    works = [c for c in checks if c.ok]
    if not works:
        return prakta_sdk.Check(False, next((c.text for c in checks if c.text), "尚未登录"))
    named = list(dict.fromkeys(c.account for c in works if c.account))
    return prakta_sdk.Check(True, works[0].text if len(works) < 2 else "", "、".join(named))


async def run_check(loaded: Loaded, context: prakta_sdk.PluginContext) -> prakta_sdk.Check:
    """Whether the plugin works as it is set up: what its ``setup.check``
    says, else one of its accounts, else its engine on the main machine. One
    with none of them needs nothing."""
    if loaded.check is not None:
        result = await loaded.check(context)
        if not isinstance(result, prakta_sdk.Check):
            raise TypeError(f"setup.check returned {type(result).__name__}, not a Check")
        return result
    if loaded.accounts:
        return await _any_account(loaded, context)
    for engine in loaded.get("workers").values():
        if context.machine is None:
            return prakta_sdk.Check(ok=False, text="主机器离线")
        state = await engine.check(context.machine)
        return prakta_sdk.Check(
            ok=state.installed and state.logged_in,
            text=state.detail or ("" if state.installed else "未安装"),
            account=str(state.extra.get("account") or ""),
        )
    return prakta_sdk.Check(ok=True)


def _item_name(item: Contribution, made: Any, obj: Any) -> str:
    if item.name:
        return item.name
    declared = getattr(made, "name", "") or getattr(obj, "name", "")
    if isinstance(declared, str) and declared:
        return declared
    return item.target.rsplit(":", 1)[1].rsplit(".", 1)[-1].lower()


@dataclass(frozen=True, slots=True)
class Made:
    """What a contribution class is constructed with: a worker gets the
    plugin's context (``Worker(context)``), a channel taking ``data_dir``
    its private directory; jobs and declared functions get the context per
    call."""

    context: Any = None
    data_dir: Path | None = None


def load(found: Found, made: Made | None = None) -> Loaded:
    """Import and make every contribution; all or nothing (``LoadError``)."""
    made = made or Made()
    loaded = Loaded(name=found.name)
    if found.source == "local" and found.root is not None:
        entry = str(found.root)
        if entry not in sys.path:
            # Appended: a plugin module never shadows the stdlib or an
            # installed package; a clash is reported by _import instead.
            sys.path.append(entry)
        loaded.root = found.root
        importlib.invalidate_caches()
    try:
        for item in found.contributions:
            try:
                obj = _import(found, item)
                instance = _make(item.kind, obj, made)
            except LoadError as exc:
                raise LoadError(f"{item.kind} {item.name or item.target}: {exc}") from exc
            except Exception as exc:
                raise LoadError(
                    f"{item.kind} {item.name or item.target}: {type(exc).__name__}: {exc}"
                ) from exc
            name = _item_name(item, instance, obj)
            loaded.items.setdefault(item.kind, {})[name] = instance
        if target := mf.check_target(found.manifest):
            loaded.check = _function(found, "setup.check", target)
        for entry in mf.accounts(found.manifest):
            what = f"accounts {entry['name']}:"
            check, sign_in = (_function(found, what, entry[k]) for k in ("check", "sign_in"))
            loaded.accounts[entry["name"]] = (check, sign_in)
    except LoadError:
        unload(loaded)
        raise
    return loaded


def _modules_in(root: Path) -> list[str]:
    """The modules imported from below ``root``, an entry of ``sys.path``."""
    below = f"{root}{os.sep}"
    out = []
    for name, module in list(sys.modules.items()):
        if not isinstance(module, ModuleType):
            continue
        place = vars(module).get("__file__")
        if place is None:
            # A folder without an __init__.py: only where it looks is known.
            with contextlib.suppress(Exception):
                place = next(iter(vars(module).get("__path__") or ()), None)
        if isinstance(place, str) and place.startswith(below):
            out.append(name)
    return out


def unload(loaded: Loaded) -> None:
    """Forget a directory plugin's modules, those it imported while running
    too, and its import path so a reload or an update imports its code afresh.
    Installed packages stay imported."""
    if loaded.root is not None:
        for name in _modules_in(loaded.root):
            sys.modules.pop(name, None)
        if str(loaded.root) in sys.path:
            sys.path.remove(str(loaded.root))
    importlib.invalidate_caches()
    loaded.items.clear()
    loaded.check = None
    loaded.accounts.clear()


class ChannelRunner(NoetaChannel):
    """Runs a ``prakta_sdk.Channel`` (``run(stop)``) under noeta's channel
    loop, which calls ``run(client, stop)``; inbound goes through the SDK
    host instead of the client."""

    def __init__(self, channel: prakta_sdk.Channel) -> None:
        self.name = channel.name
        self.channel = channel

    async def run(self, client: Any, stop: asyncio.Event) -> None:
        await self.channel.run(stop)


def as_noeta_channel(channel: Any) -> NoetaChannel:
    if isinstance(channel, NoetaChannel):
        return channel
    return ChannelRunner(channel)
