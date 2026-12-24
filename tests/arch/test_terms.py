# ruff: noqa: RUF001
"""What the owner reads uses the usual terms, one word per concept."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

#: Phrase -> what it is called.
OLD = {
    "助理": "Bot",
    "思考强度": "推理强度",
    "等你定": "待确认",
    "等你合": "待合并",
    "等你看": "待查看",
    "点头": "确认",
    "先不管": "忽略",
    "看改动": "查看变更",
    "做完了": "已完成",
    "没做完": "未完成",
    "没做成": "失败",
    "正在做": "运行中",
    "停下来": "停止",
    "停下了": "已停止",
    "写代码的引擎": "编码 Agent",
    "能做的事": "操作",
    "会报告的事": "触发事件",
    "定时的活": "定时任务",
    "接着做": "继续",
    "干活": "运行",
    "开工": "运行",
    "起一个": "启动",
    "起 Worker": "启动 Worker",
    "模型来源": "模型服务",
    "试一试": "",
    "再试一次": "重试",
    "没保存上": "保存失败",
    "没发出去": "发送失败",
    "关于你": "个人资料",
}
WRITTEN = re.compile(r"\.(py|tsx?|json)$")
#: Written for Bots or by people in a made-up world, or test data.
NOT_SHOWN = re.compile(r"/(tests?|mock|seed|dist|node_modules|__pycache__|\.venv)/|\.test\.")
COMMENT = re.compile(r"^\s*(#|//|\*|/\*)")


def old_phrases() -> list[str]:
    found = []
    for folder in ("server/prakta", "sdk/prakta_sdk", "plugins", "web/shell/src"):
        for path in sorted((REPO / folder).rglob("*")):
            name = path.relative_to(REPO).as_posix()
            if not WRITTEN.search(name) or NOT_SHOWN.search(f"/{name}") or not path.is_file():
                continue
            for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
                if COMMENT.match(line):
                    continue
                found += [
                    f"{name}:{number}: {old} -> {new}" for old, new in OLD.items() if old in line
                ]
    return found


def test_no_old_phrase_is_left() -> None:
    assert old_phrases() == []
