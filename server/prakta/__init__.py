from importlib.metadata import version
from typing import ClassVar

__version__ = version("prakta")


class Facade:
    """Base class for every server block facade (Decision 2).

    A block's public surface is its ``__init__.py`` re-exported facade plus
    the value types it documents. ``dependencies`` lists the *hard*
    constructor dependencies as facade classes; the graph must stay acyclic
    and match the composition root in :mod:`prakta.app` (enforced by
    ``tests/arch/test_facade_graph.py``). Runtime-wired seams (extensions,
    handlers registered after construction) are not dependencies and are
    installed by the composition root through explicit ``register_*``
    methods.
    """

    dependencies: ClassVar[tuple[type["Facade"], ...]] = ()
