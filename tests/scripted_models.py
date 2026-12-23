"""A model source answering from a script."""

from __future__ import annotations

from typing import Any

from prakta.models import Models, Source
from prakta_sdk import ModelSource, SourceModel


async def connect(models: Models, provider: Any, *names: str) -> None:
    """Have ``provider`` serve ``names``, the first one as the default."""
    found = ModelSource(
        api="openai_compat",
        base_url="http://scripted.invalid/v1",
        models=tuple(SourceModel(id=name) for name in names),
    )
    models.add_source(
        Source(id="scripted", title="Scripted", found=found, factory=lambda _source: provider)
    )
    await models.refresh()
    await models.set_default(model=names[0])
