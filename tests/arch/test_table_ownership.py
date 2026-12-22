"""Each Prakta table is read and written by one block only; others go
through that block's facade."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

SERVER = Path(__file__).resolve().parents[2] / "server" / "prakta"
SQL_TABLE = re.compile(r"\b(?:FROM|INTO|UPDATE|JOIN|TABLE)\s+prakta\.([a-z_]+)")
#: Key/value tables every block may use under its own keys.
SHARED = {"settings"}


def table_users() -> dict[str, set[str]]:
    users: dict[str, set[str]] = defaultdict(set)
    for path in SERVER.rglob("*.py"):
        parts = path.relative_to(SERVER).parts
        block = parts[0] if len(parts) > 1 else "(top level)"
        if block == "db":
            continue
        for table in SQL_TABLE.findall(path.read_text()):
            users[table].add(block)
    return users


def test_every_table_has_one_owning_block() -> None:
    shared = {
        table: sorted(blocks)
        for table, blocks in table_users().items()
        if len(blocks) > 1 and table not in SHARED
    }
    assert shared == {}, f"tables used by more than one block: {shared}"
