import shutil
from dataclasses import dataclass


@dataclass(frozen=True)
class Software:
    """One package that the app or its agents need; looked up at every call, never stored."""

    name: str  # the package the admin installs; its commands may have other names
    purpose: str  # what does not work without it
    commands: dict[str, str | None]  # each command of the package -> its path in the PATH of the app; None = missing

    @staticmethod
    def find_all() -> list[Software]:
        """Every package the app or its agents run; each command is looked up now in the PATH the agents get too."""

        def found(*commands: str) -> dict[str, str | None]:
            return {command: shutil.which(command) for command in commands}

        # Only what the code runs, or what `AGENTS.template.md` tells the agents to run. No `rg`: both CLIs bring one.
        return [
            Software("git", "the history of every project; the app does not start without it", found("git")),
            Software("claude", "Claude agents", found("claude")),
            Software("codex", "Codex agents", found("codex")),
            Software("uv", "the scripts agents keep in tools/ of a project", found("uv")),
            Software("poppler", "agents read PDF files", found("pdftotext", "pdftoppm")),
        ]
