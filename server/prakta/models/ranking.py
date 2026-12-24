"""Which model to start with when the owner has picked none yet."""

from __future__ import annotations

import re
from collections.abc import Iterable


def _words(*patterns: str) -> re.Pattern[str]:
    """Whole words of a name: "gemini" is no "mini", "latest" no "test"."""
    return re.compile(rf"(?<![a-z])(?:{'|'.join(patterns)})(?![a-z])", re.IGNORECASE)


#: Not for talking and using tools, whatever family they are of.
_OTHER_WORK = _words(
    "(?:load)?test", "bench(?:mark)?", "embed(?:ding)?s?", "rerank(?:er)?", "moderation",
    "images?", "imagen", "dall", "videos?", "sora", "veo", "seedream", "seedance", "seededit",
    "tts", "asr", "audio", "speech", "voice", "whisper", "transcri(?:be|ption)", "realtime",
    "ocr", "guard",
)  # fmt: skip
#: The small one of a family: only when there is no larger.
_SMALL = _words("mini", "nano", "lite", "flash", "haiku", "small", "tiny", "air", "turbo")
#: Families that work well with tools, the best first.
_FAMILIES = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"opus",
        r"sonnet",
        r"gpt-?\d",
        r"gemini",
        r"claude",
        r"glm",
        r"kimi",
        r"deepseek",
        r"qwen",
        r"minimax",
        r"doubao|seed",
    )
)
_VERSION = re.compile(r"(?<![\d.])\d{1,2}(?:[.-]\d{1,2})*(?![\d.]|\w)")


def _version(name: str) -> tuple[int, ...]:
    """The first version in a name: ``5-6`` and ``5.6`` alike; a date is none."""
    found = _VERSION.search(name)
    return tuple(int(part) for part in re.split(r"[.-]", found.group())) if found else ()


def suggest(models: Iterable[str]) -> str:
    """The best known of ``models`` to work with, the newest of its family;
    ``""`` when none is known."""

    def rank(name: str) -> tuple[bool, int, tuple[int, ...], int] | None:
        if _OTHER_WORK.search(name):
            return None
        family = next((i for i, f in enumerate(_FAMILIES) if f.search(name)), None)
        if family is None:
            return None
        version = tuple(-part for part in _version(name))
        # A longer name of the same version is a special build of it.
        return (bool(_SMALL.search(name)), family, (*version, 1), len(name))

    ranked = [(key, name) for name in models if (key := rank(name)) is not None]
    return min(ranked)[1] if ranked else ""
