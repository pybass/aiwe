"""The git history of the project folders."""

import os
import shutil
import subprocess
import threading
from typing import TYPE_CHECKING

from aiwe.core.db.models import FileChange, FileChangeKind
from aiwe.core.errors import AiweError
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core


class GitService(Service):
    """The local git repository in every project folder: only the app writes its history."""

    def __init__(self, core: Core) -> None:
        """AiweError when the server has no git: no project could be created."""
        super().__init__(core)
        git = shutil.which("git")
        if git is None:
            raise AiweError("git is not in the PATH of the app")
        self._git = git
        # By project dirname. Two agents may end in one project at once, and a repository takes one commit at a time.
        self._locks: dict[str, threading.Lock] = {}

    def init(self, project_dirname: str) -> None:
        """Make the folder of project *project_dirname* a repository and commit all that is in it as `New project`."""
        self._run(project_dirname, "init", "--quiet", "--initial-branch=main")
        self._run(project_dirname, "add", "--all")
        self._run(project_dirname, "commit", "--quiet", "--message", "New project")

    def commit(self, project_dirname: str, message: str) -> list[FileChange]:
        """Commit all that changed in the folder of project *project_dirname* as *message*, and return the files of the commit.

        No change makes no commit, and gives an empty list. AiweError when git fails: the changes stay in the folder,
        and the next commit takes them.
        """
        with self._locks.setdefault(project_dirname, threading.Lock()):
            self._run(project_dirname, "add", "--all")
            # Asked of the index, not of `git status`: status also reports a change inside a repository an agent
            # cloned into the folder, which `add` cannot stage, and `commit` fails with nothing staged.
            # `-z`: a status and a path come each ended by a NUL, the path raw: git quotes a name with other than
            # ASCII letters without it. `--no-renames`: a moved file would come as one status with two paths.
            fields = self._run(project_dirname, "diff", "--cached", "--name-status", "--no-renames", "-z").split("\0")[:-1]
            if fields:
                self._run(project_dirname, "commit", "--quiet", "--message", message)
            # Any other status is a change of the content: `M`, or `T` for a file that became a symlink or back.
            kinds = {"A": FileChangeKind.NEW, "D": FileChangeKind.DELETED}
            pairs = zip(fields[::2], fields[1::2], strict=True)
            return [FileChange(path=path, kind=kinds.get(status, FileChangeKind.CHANGED)) for status, path in pairs]

    def _run(self, project_dirname: str, *args: str) -> str:
        """Run git with *args* in the folder of project *project_dirname*, under the app's own name, and return its stdout.

        AiweError with git's reason when git fails.
        """
        env = {
            **os.environ,
            # Without the git config of the server's account: signing or a global hooks path would break a commit.
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            # git looks for a repository in the parent folders too. In a project folder with no `.git` it must fail,
            # not write to a repository the data dir happens to be inside.
            "GIT_CEILING_DIRECTORIES": str(self.core.projects_dir),
            "GIT_AUTHOR_NAME": "aiwe",
            "GIT_AUTHOR_EMAIL": "aiwe@localhost",
            "GIT_COMMITTER_NAME": "aiwe",
            "GIT_COMMITTER_EMAIL": "aiwe@localhost",
        }
        argv = [self._git, "-C", str(self.core.projects_dir / project_dirname), *args]
        try:
            proc = subprocess.run(argv, env=env, capture_output=True, text=True, check=True)  # noqa: S603 -- fixed argv, resolved binary, no shell
        except subprocess.CalledProcessError as e:
            raise AiweError(f"git {args[0]} failed: {e.stderr.strip()}") from e
        return proc.stdout
