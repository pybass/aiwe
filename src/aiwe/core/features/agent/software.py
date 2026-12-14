"""The packages the app and its agents run on the server: where their commands are, and which version is installed."""

import re
import shutil
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class Software:
    """One package that the app or its agents need; looked up at every call, never stored."""

    name: str  # the package the admin installs; its commands may have other names
    purpose: str  # what does not work without it
    commands: dict[str, str | None]  # each command of the package -> its path in the PATH of the app; None = missing
    version: str | None  # what its first command prints as its version; None = the command is missing or printed none

    @staticmethod
    def find_all() -> list[Software]:
        """Every package the app or its agents run; each command is looked up now in the PATH the agents get too.

        Each package's first command runs once to print its version, which takes up to a second for a CLI.
        """

        def found(name: str, purpose: str, version_flag: str, *commands: str) -> Software:
            paths = {command: shutil.which(command) for command in commands}
            first = paths[commands[0]]
            return Software(name, purpose, paths, None if first is None else _version(first, version_flag))

        # Only what the code runs, or what `AGENTS.template.md` tells the agents to run. No `rg`: both CLIs bring one.
        return [
            found("git", "the history of every project; the app does not start without it", "--version", "git"),
            found("claude", "Claude agents", "--version", "claude"),
            found("codex", "Codex agents", "--version", "codex"),
            found("uv", "the scripts agents keep in tools/ of a project", "--version", "uv"),
            found("poppler", "agents read PDF files", "-v", "pdftotext", "pdftoppm"),
        ]


def _version(path: str, flag: str) -> str | None:
    """The first version number that the command at *path* prints, to stdout or stderr, when run with *flag*.

    None when it prints none, or does not end in 10 seconds: the page that lists the software must still open.
    """
    try:
        proc = subprocess.run([path, flag], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=10, check=False)  # noqa: S603 -- fixed argv, resolved binary, no shell
    except subprocess.TimeoutExpired:
        return None
    found = re.search(r"\d+(?:\.\d+)+", proc.stdout + proc.stderr)
    return None if found is None else found.group()
