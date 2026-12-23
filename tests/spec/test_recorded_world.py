"""The recorded demo world the shell's tests run on still answers as the API does.

A failure here means: record it again (``prakta-demo record``).
"""

from __future__ import annotations

import json
import re

from tests.spec.contract import REPO_ROOT, assert_matches, load_api_spec

RECORDED = REPO_ROOT / "web" / "shell" / "src" / "mock" / "world.json"


def test_every_recorded_answer_matches_its_operation() -> None:
    operations = [
        (re.compile(re.sub(r"\{\w+\}", "[^/]+", path)), item["get"]["operationId"])
        for path, item in load_api_spec()["paths"].items()
        if "get" in item
    ]
    # A path written out goes before one with a name to fill in.
    operations.sort(key=lambda o: o[0].pattern.count("[^/]+"))
    answers = json.loads(RECORDED.read_text("utf-8"))["answers"]
    assert answers
    for asked, answer in answers.items():
        path = asked.partition("?")[0]
        operation = next((name for pattern, name in operations if pattern.fullmatch(path)), None)
        assert operation, f"the API has no GET {asked}"
        assert_matches(operation, 200, answer)
