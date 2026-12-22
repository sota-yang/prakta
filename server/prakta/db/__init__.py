"""The ``db`` block: connection pool, migrations, transactions, notifications.

This is the block's only public entry point (architecture rule 5): other blocks
do ``from prakta.db import Database`` and never reach submodules.
"""

from .migrate import (
    MIGRATIONS_DIR,
    applied_versions,
    migrate,
    migration_files,
)
from .pool import LIVE_CHANNEL, Database, listen, notify, transaction

run_migrations = migrate

__all__ = [
    "LIVE_CHANNEL",
    "MIGRATIONS_DIR",
    "Database",
    "applied_versions",
    "listen",
    "migrate",
    "migration_files",
    "notify",
    "run_migrations",
    "transaction",
]
