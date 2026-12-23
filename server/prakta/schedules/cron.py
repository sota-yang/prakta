"""Five-field cron expressions (minute hour day-of-month month day-of-week)
evaluated on a timezone's wall clock, plus the shell's short "when" text."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_ALIASES = {
    "@hourly": "0 * * * *",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@weekly": "0 0 * * 0",
    "@monthly": "0 0 1 * *",
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
}
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
_FIELDS = (
    ("minute", 0, 59, []),
    ("hour", 0, 23, []),
    ("day of month", 1, 31, []),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _DAYS),
)
#: Searching further than this for the next run means the expression never fires.
_HORIZON = timedelta(days=366 * 5)


@dataclass(frozen=True, slots=True)
class Cron:
    expr: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday
    any_day: bool
    any_weekday: bool

    def matches_day(self, day: datetime) -> bool:
        weekday = (day.weekday() + 1) % 7
        if self.any_day or self.any_weekday:
            return day.day in self.days and weekday in self.weekdays
        # Both restricted: either matches, as in Vixie cron.
        return day.day in self.days or weekday in self.weekdays


def _value(text: str, lo: int, names: list[str]) -> int:
    lowered = text.lower()
    if lowered in names:
        return names.index(lowered) + (lo if names is _MONTHS else 0)
    if not text.isdigit():
        raise ValueError(f"{text!r} is not a number")
    return int(text)


def _field(text: str, label: str, lo: int, hi: int, names: list[str]) -> frozenset[int]:
    out: set[int] = set()
    for part in text.split(","):
        body, _, step_text = part.partition("/")
        step = int(step_text) if step_text.isdigit() else 0 if step_text else 1
        if step < 1:
            raise ValueError(f"{label}: bad step in {part!r}")
        if body == "*":
            start, end = lo, hi
        elif "-" in body:
            a, b = body.split("-", 1)
            start, end = _value(a, lo, names), _value(b, lo, names)
        else:
            start = _value(body, lo, names)
            end = hi if step_text else start
        if not (lo <= start <= hi and lo <= end <= hi and start <= end):
            raise ValueError(f"{label}: {part!r} is outside {lo}-{hi}")
        out.update(range(start, end + 1, step))
    return frozenset(out)


def parse(expr: str) -> Cron:
    """Parse ``expr``; raises ``ValueError`` saying which field is wrong."""
    text = _ALIASES.get(expr.strip().lower(), expr.strip())
    parts = text.split()
    if len(parts) != 5:
        raise ValueError(f"{expr!r} needs five fields: minute hour day month weekday")
    values = [
        _field(part, label, lo, hi, names)
        for part, (label, lo, hi, names) in zip(parts, _FIELDS, strict=True)
    ]
    weekdays = frozenset(d % 7 for d in values[4])
    return Cron(
        expr=text,
        minutes=values[0],
        hours=values[1],
        days=values[2],
        months=values[3],
        weekdays=weekdays,
        any_day=parts[2] == "*",
        any_weekday=parts[4] == "*",
    )


def zone(name: str) -> ZoneInfo:
    """The IANA timezone ``name``; ``ValueError`` when unknown."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"{name!r} is not a known timezone") from exc


def next_run(cron: Cron, after: datetime, timezone: str) -> datetime:
    """The first wall-clock minute in ``timezone`` strictly after ``after``
    that ``cron`` matches, as an aware UTC datetime."""
    tz = zone(timezone)
    local = after.astimezone(tz).replace(tzinfo=None, second=0, microsecond=0)
    current = local + timedelta(minutes=1)
    limit = current + _HORIZON
    while current < limit:
        if current.month not in cron.months:
            year, month = (
                (current.year + 1, 1) if current.month == 12 else (current.year, current.month + 1)
            )
            current = datetime(year, month, 1)
            continue
        if not cron.matches_day(current):
            current = datetime(current.year, current.month, current.day) + timedelta(days=1)
            continue
        if current.hour not in cron.hours:
            current = current.replace(minute=0) + timedelta(hours=1)
            continue
        if current.minute not in cron.minutes:
            current += timedelta(minutes=1)
            continue
        found = current.replace(tzinfo=tz).astimezone(UTC)
        if found > after:
            return found
        current += timedelta(minutes=1)
    raise ValueError(f"{cron.expr!r} never fires")


_WEEKDAY_TEXT = "日一二三四五六"
_TIME = r"([01]?\d|2[0-3]):([0-5]\d)"


def describe(expr: str) -> str:
    """The shell's short text for common expressions (``每天 09:00``,
    ``工作日 09:30``, ``每周三 11:00``); otherwise the expression itself."""
    try:
        cron = parse(expr)
    except ValueError:
        return expr
    parts = cron.expr.split()
    if len(cron.minutes) == 1 and not parts[0].startswith("*") and parts[3] == "*":
        minute = next(iter(cron.minutes))
        times = "、".join(f"{h:02d}:{minute:02d}" for h in sorted(cron.hours))
        if parts[1] != "*" and "/" not in parts[1]:
            if parts[2] == "*" and parts[4] == "*":
                return f"每天 {times}"
            if parts[2] == "*" and cron.weekdays == frozenset({1, 2, 3, 4, 5}):
                return f"工作日 {times}"
            if parts[2] == "*" and len(cron.weekdays) == 1:
                return f"每周{_WEEKDAY_TEXT[next(iter(cron.weekdays))]} {times}"
            if parts[4] == "*" and len(cron.days) == 1:
                return f"每月 {next(iter(cron.days))} 日 {times}"
        if parts[1:] == ["*", "*", "*", "*"]:
            return "每小时" if minute == 0 else f"每小时第 {minute} 分"
    if parts[0].startswith("*/") and parts[1:] == ["*", "*", "*", "*"]:
        return f"每 {parts[0][2:]} 分钟"
    return cron.expr


def from_description(text: str) -> str:
    """The cron expression for a :func:`describe` text (``每天 09:00``,
    ``每天 12:00、18:00``, ``工作日 09:30``, ``每周三 11:00``,
    ``每月 1 日 09:00``); ``ValueError`` for anything else."""
    text = text.strip()
    match = re.fullmatch(
        rf"(每天|工作日|每周([日一二三四五六天])|每月\s*([1-9]|[12]\d|3[01])\s*日)"
        rf"\s*({_TIME}(?:\s*[、,]\s*{_TIME})*)",
        text,
    )
    if not match:
        raise ValueError(f"{text!r} is not a schedule I can read; give a cron expression")
    times = re.findall(_TIME, match.group(4))
    minutes = {int(m) for _, m in times}
    if len(minutes) != 1:
        raise ValueError(f"{text!r}: the times must share their minutes")
    hours = ",".join(str(int(h)) for h, _ in times)
    minute = minutes.pop()
    if match.group(3):
        return f"{minute} {hours} {match.group(3)} * *"
    if match.group(1) == "每天":
        weekday = "*"
    elif match.group(1) == "工作日":
        weekday = "1-5"
    else:
        weekday = str(_WEEKDAY_TEXT.index(match.group(2).replace("天", "日")))
    return f"{minute} {hours} * * {weekday}"


def local_timezone() -> str:
    """This machine's IANA timezone name, or ``UTC`` when it cannot tell."""
    candidates = [os.environ.get("TZ", "").lstrip(":")]
    try:
        link = os.readlink("/etc/localtime")
        candidates.append(link.split("zoneinfo/", 1)[1] if "zoneinfo/" in link else "")
    except OSError:
        pass
    try:
        candidates.append(Path("/etc/timezone").read_text().strip())
    except OSError:
        pass
    for name in candidates:
        if name:
            try:
                zone(name)
            except ValueError:
                continue
            return name
    return "UTC"
