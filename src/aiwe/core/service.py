from typing import TYPE_CHECKING

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core


class Service:
    """Base of every feature service: it reaches the data and the other services through Core."""

    def __init__(self, core: Core) -> None:
        self.core = core

    def on_start(self) -> None:
        """Called once by `Core.start`, after every service is built."""

    def on_stop(self) -> None:
        """Called once by `Core.stop`, while the database is still open."""
