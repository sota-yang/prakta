"""Ask ids and the words of the asks Prakta writes itself."""

# ruff: noqa: RUF001
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

#: The ``Ask.source`` of each table source.
SOURCE_VIEW = {
    "agent": "conversation",
    "noeta": "conversation",
    "worker": "worker",
    "model_failure": "system",
}

#: Table sources of asks carrying an action applied on approval; ``agent_file``
#: rows predate the generic source and hold only file changes.
ACTION_SOURCES = ("action", "agent_file")
#: The action of an outside-chat agent's change to a protected agent file.
FILE_CHANGE = "agent_file_change"
#: The options of an action ask; the first approves.
ACTION_OPTIONS = ("批准", "拒绝")

_AUTH = re.compile(
    r"\b(401|403)\b|unauthori[sz]ed|authentication|invalid[ _-]?(api[ _-]?)?key|"
    r"token (has )?expired|login|not logged in|forbidden",
    re.IGNORECASE,
)
_QUOTA = re.compile(
    r"\b429\b|quota|rate[ _-]?limit|usage limit|insufficient|credit|too many requests",
    re.IGNORECASE,
)

#: noeta approval choice ids and how the shell labels them.
APPROVAL_LABELS = {"allow": "允许", "deny": "不允许"}

#: ``detail.kind`` of an ask an agent's ``ask_owner`` call recorded: the task
#: never parked, so its answer goes into the conversation as a message.
AGENT_ASK = "ask_owner"


def _digest(*parts: str) -> str:
    return hashlib.sha1("\0".join(parts).encode()).hexdigest()[:12]


def noeta_ask_id(task_id: str, request_id: str) -> str:
    """The ask id of a noeta approval/question (stable per request)."""
    return f"a-{_digest('noeta', task_id, request_id)}"


def worker_ask_id(run_id: str, ask_id: str) -> str:
    """The ask id of a worker's ``asked`` event."""
    return f"a-{_digest('worker', run_id, ask_id)}"


def failure_ask_id(session_id: str, key: str) -> str:
    return f"a-{_digest('failure', session_id, key)}"


_NO_MODEL = re.compile(r"model '([^']*)' (?:is not in the catalog|has no enabled provider)")
#: The model an agent runs on while the owner has set no default.
UNSET_MODEL = "default"


def classify_failure(text: str) -> str | None:
    """``no_model`` | ``auth_expired`` | ``quota`` for a model error the
    owner must act on."""
    if _NO_MODEL.search(text):
        return "no_model"
    if _QUOTA.search(text):
        return "quota"
    if _AUTH.search(text):
        return "auth_expired"
    return None


@dataclass(frozen=True, slots=True)
class Wording:
    title: str
    question: str
    facts: tuple[tuple[str, str], ...]
    options: tuple[str, ...]


def missing_model(message: str) -> str:
    """The model a ``no_model`` failure names (``default``: none is set)."""
    found = _NO_MODEL.search(message)
    return found.group(1) if found else UNSET_MODEL


def failure_wording(failure: str, *, who: str, message: str, resets_at: str = "") -> Wording:
    """What a model-call failure ask says: the reason, what to do, the impact."""
    if failure == "no_model":
        model = missing_model(message)
        if model == UNSET_MODEL:
            return Wording(
                title="还没设默认模型：到 设置 → 模型来源 加一个",
                question=(
                    "**还没设默认模型，助手回不了话。**\n\n"
                    "到 设置 → 模型来源 加一个，再把话发一遍。"
                ),
                facts=(
                    ("问题", "还没有可用的模型，也就没有默认模型"),
                    (
                        "怎么改",
                        "到 设置 → 模型来源 加一个模型服务和它的模型，设成默认；再把刚才的话发一遍",
                    ),
                    ("影响", "SOUL.md 里没写 model 的助手都回不了话"),
                ),
                options=("加好了", "先不管"),
            )
        return Wording(
            title=f"模型 {model} 用不了：到 设置 → 模型来源 加上它",
            question=(
                f"**模型 {model} 不在模型列表里，或它的服务关着。**\n\n"
                "加上它，或在 SOUL.md 里换一个？"
            ),
            facts=(
                ("问题", message or f"模型 {model} 不在模型列表里"),
                (
                    "怎么改",
                    f"到 设置 → 模型来源 加上 {model} 并打开它的服务，或在 SOUL.md 开头换一个模型",
                ),
                ("影响", "用它的助手回不了话"),
            ),
            options=("加好了", "先不管"),
        )
    if failure == "quota":
        when = f"，{resets_at} 恢复" if resets_at else ""
        return Wording(
            title=f"{who} 的额度用完了",
            question=f"**{who} 的额度用完了{when}。**\n\n要等它恢复，还是先不管？",
            facts=(
                ("问题", message or "模型调用被拒：额度用完了"),
                (
                    "怎么改",
                    f"等到 {resets_at} 额度恢复，或换一个模型"
                    if resets_at
                    else "换一个模型，或等额度恢复",
                ),
                ("影响", "用它的对话都停在这一步"),
            ),
            options=("等恢复了接着做", "先不管"),
        )
    return Wording(
        title=f"{who} 的登录过期了",
        question=f"**{who} 的登录过期了。**\n\n重新登录后接着做？",
        facts=(
            ("问题", message or "模型调用被拒：登录过期了"),
            ("怎么改", "在设置里重新登录（模型的密钥，或写代码助手的账号）"),
            ("影响", "用它的对话都停在这一步"),
        ),
        options=("重新登录好了，接着做", "先不管"),
    )


def answer_message(question: str, answer: str, draft: str = "") -> str:
    """The message an agent's question is answered with in its conversation."""
    text = f"主人回答了「{question.strip()}」：{answer.strip()}"
    if draft.strip():
        text += f"\n\n草稿：\n{draft.strip()}"
    return text


def approves(text: str, picked: int | None) -> bool:
    """Whether an answer to an action ask approves it: its first option, or
    typed text that says yes."""
    if picked is not None:
        return picked == 0
    word = text.strip().lower()
    return word.startswith(("批准", "同意", "allow", "yes", "approve")) or word == "ok"


def call_summary(tool: str, arg: dict[str, Any]) -> str:
    """A tool call in one line: its name and main argument."""
    for key in ("command", "file_path", "path", "pattern", "url", "query", "description"):
        value = arg.get(key)
        if isinstance(value, str) and value:
            return f"{tool} {value}".strip()
    return tool
