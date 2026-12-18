"""`Core`, the app without an interface, and `Services`, the list of its features."""

import fcntl
import os
from pathlib import Path

from aiwe.core.db.db import Db
from aiwe.core.errors import AiweError
from aiwe.core.features.agent.service import AgentService
from aiwe.core.features.chat.service import ChatService
from aiwe.core.features.dictation.service import DictationService
from aiwe.core.features.dictation.voxo import Voxo
from aiwe.core.features.file.service import FileService
from aiwe.core.features.git.service import GitService
from aiwe.core.features.message.service import MessageService
from aiwe.core.features.project.service import ProjectService
from aiwe.core.features.taskwe.connection import TaskweConnection
from aiwe.core.features.taskwe.service import TaskweService
from aiwe.core.features.user.service import UserService


class Services:
    """Every feature service, listed by hand: a service is added here and nowhere else."""

    def __init__(self, core: Core) -> None:
        """Build one service per feature over *core*. None of them may touch another while this runs."""
        self.agent = AgentService(core)
        self.chat = ChatService(core)
        self.dictation = DictationService(core)
        self.file = FileService(core)
        self.git = GitService(core)
        self.message = MessageService(core)
        self.project = ProjectService(core)
        self.taskwe = TaskweService(core)
        self.user = UserService(core)

    def start_all(self) -> None:
        """Start the services in the order they were built."""
        for service in vars(self).values():  # every field is a service
            service.on_start()

    def stop_all(self) -> None:
        """Stop them in the reverse order, so nothing is torn down under a service still using it."""
        for service in reversed(vars(self).values()):
            service.on_stop()


class Core:
    """A container, not a layer with behaviour: it owns the data and the feature services over it.

    The data dir holds `aiwe.db`, the one database of the app, `projects/`, one folder per project, `bin/`, the `aiwe`
    command the agents run, and `aiwe.lock`, held by the server that runs on it. A file `aiwe.db.v<N>` there is a copy
    of the database at schema version N, made before it was migrated.
    Core is also the lifecycle: building it starts no work, and only the server calls `start`.
    """

    def __init__(
        self, data_dir: Path, app_url: str | None = None, voxo: Voxo | None = None, taskwe: TaskweConnection | None = None
    ) -> None:
        """*app_url* is where a command an agent runs reaches the server of this core; None = the core has no server.

        *voxo* is where the voxo of a dictation answers; None = no dictation can start. *taskwe* is the taskwe whose
        users chat with agents of this app; None = there is none.
        """
        self.app_url = app_url
        self.voxo = voxo
        self.taskwe = taskwe
        self.data_dir = data_dir.resolve()
        self.projects_dir = self.data_dir / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self.db = Db(self.data_dir / "aiwe.db")
        self.services = Services(self)

    def start(self) -> None:
        """Lock the data dir, then start the services. Raises `AiweError` when another server runs on the data dir.

        The lock is held until the process exits, a crash included: a second server would fail the messages the
        agents of this one write.
        """
        # A bare descriptor: a file object would drop the lock when collected. Nothing closes it; the exit of the
        # process does.
        fd = os.open(self.data_dir / "aiwe.lock", os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            os.close(fd)
            raise AiweError(f"{self.data_dir} is in use by another aiwe: stop it first") from e
        # Written only under the lock, so a refused second server cannot wipe the pid of the first.
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode())
        self.services.start_all()

    @staticmethod
    def server_pid(data_dir: Path) -> int | None:
        """The pid of the server that runs on *data_dir*, or None when none does."""
        lock = data_dir / "aiwe.lock"
        if not lock.exists():
            return None
        with lock.open() as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return int(f.read())
        return None

    def stop(self) -> None:
        """Stop the services, then close the database: a service may still write while it stops."""
        self.services.stop_all()
        self.db.close()
