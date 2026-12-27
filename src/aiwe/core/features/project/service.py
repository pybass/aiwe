"""The projects: creating one, finding the projects of a user, its title, dirname and default agent, and who may open it."""

import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import takewhile
from pathlib import Path
from typing import override

from jinja2 import Environment

from aiwe.core.db.models import SYSTEM_PROJECT_DIRNAME, Chat, ChatKey, Project, ProjectRole
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.chat.service import ChatMark
from aiwe.core.features.file.folder import make_aiwe_dir
from aiwe.core.service import Service


@dataclass(frozen=True)
class ProjectOverview:
    """A project as the list of a user's projects shows it."""

    project: Project
    role: ProjectRole  # of the user the list is for
    description: str | None  # the first paragraph of its `README.md` after the title, on one line; None = it has none
    # The open chats, neither finished nor in the trash, where something happened last, the latest first: three at most,
    # the project chat never
    last_chats: list[Chat]
    marks: dict[int, ChatMark]  # by chat number: the mark of each chat of the project that has one
    roles: dict[str, ProjectRole]  # by username: every user the project is open to, managers first, then by username
    # When something last happened in a chat outside the trash, a finished one too, but not the project chat; with no such
    # chat, when the project was created
    active_at: datetime


class ProjectService(Service):
    """Owner of the `projects` and `project_access` tables, and of the project folders under the data dir's `projects/`."""

    @override
    def on_start(self) -> None:
        """Make the system project when the admin has none yet, and bring the app's files of every project folder up to date.

        A folder made by an older version of the app gets an empty `RULES.md` when it has none, the system project an
        empty `SERVER-RULES.md` too, and `AGENTS.md` as this version writes it.
        """
        self.create_system_project()
        for row in self.core.db.conn.execute("SELECT dirname FROM projects").fetchall():
            folder = self.core.projects_dir / row["dirname"]
            if not folder.is_dir():  # a folder deleted by hand must not keep the app from starting
                continue
            names = ["RULES.md", "SERVER-RULES.md"] if row["dirname"] == SYSTEM_PROJECT_DIRNAME else ["RULES.md"]
            for name in names:
                if not (folder / name).exists():
                    (folder / name).write_text("")
            self.write_agents_md(row["dirname"])

    def write_agents_md(self, project_dirname: str) -> None:
        """Write `AGENTS.md`, the app's rules for agents, into the folder of project *project_dirname*, unless it is current.

        The rules of the server and of the project are in it: `SERVER-RULES.md` of the system project and `RULES.md` of
        this one, as they are on the disk now. The system project gets a section of its own about `SERVER-RULES.md`.
        """
        # The text is Markdown for an agent, not HTML. The block tags leave no empty lines behind.
        environment = Environment(autoescape=False, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)  # noqa: S701 -- escaping would change the rules an agent reads
        template = environment.from_string((Path(__file__).parent / "AGENTS.template.md").read_text())
        text = template.render(
            system_project=project_dirname == SYSTEM_PROJECT_DIRNAME,
            server_rules=self._read_rules(SYSTEM_PROJECT_DIRNAME, "SERVER-RULES.md"),
            project_rules=self._read_rules(project_dirname, "RULES.md"),
        )
        file = self.core.projects_dir / project_dirname / "AGENTS.md"
        # A current file is left alone: two agents may start in a project at once, and one would read the file while
        # the other writes it.
        if not file.is_file() or file.read_text() != text:
            file.write_text(text)

    def prepare_run(self, chat_key: ChatKey) -> Path:
        """Make the folder of the project ready for a run of an agent, and return the temp folder of the run.

        The folder gets the current `AGENTS.md`, whose rules may have changed since the last run, and the folders of `.aiwe`
        an agent writes to. The temp folder is one for all the agents of chat *chat_key*, those of its side chats too, so
        an agent finds what another one left there.
        """
        self.write_agents_md(chat_key.project_dirname)
        aiwe_dir = make_aiwe_dir(self.core.projects_dir / chat_key.project_dirname)
        tmp_dir = aiwe_dir / "scratch" / str(chat_key.chat_number)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        (aiwe_dir / "drafts").mkdir(exist_ok=True)  # the rules for agents name it as a folder that is there
        return tmp_dir

    def _read_rules(self, project_dirname: str, name: str) -> str:
        """The text of the rules file *name* of project *project_dirname*, without the space around it; empty when it has none."""
        file = self.core.projects_dir / project_dirname / name
        # An agent wrote the file. Bytes that are no UTF-8 must not fail every run, the one that repairs the file too.
        return file.read_text(encoding="utf-8", errors="replace").strip() if file.is_file() else ""

    def create_project(self, username: str, project_dirname: str, title: str) -> None:
        """Add a project, make user *username* its manager, and make its folder; the spaces around *title* are dropped.

        The folder starts as a git repository with one commit: `README.md`, `RULES.md` and `.gitignore`. `AGENTS.md`
        is there too, outside the history. InvalidOperationError for a dirname not of 1 to 64 lowercase letters, digits
        and dashes, a taken dirname, a folder of that name already in `projects/`, or an empty title.
        """
        _ensure_dirname(project_dirname)
        title = _clean_title(title)
        self._create(username, project_dirname, title, f"# {title}\n")

    def create_system_project(self) -> None:
        """Make the system project, with the admin as its manager; a no-op while the app has no admin, and once it is made.

        It is a project like any other, known by its dirname, with one more file: `SERVER-RULES.md`, empty at first, holds
        the rules of the server. InvalidOperationError for a folder of that name already in `projects/`.
        """
        conn = self.core.db.conn
        admin = conn.execute("SELECT username FROM users WHERE is_admin = 1").fetchone()
        sql = "SELECT 1 FROM projects WHERE dirname = ?"
        if admin is None or conn.execute(sql, (SYSTEM_PROJECT_DIRNAME,)).fetchone() is not None:
            return
        readme = (
            "# System\n\nThe system project of this server. SERVER-RULES.md holds the rules for the agents of every"
            " project. An agent here may work on the whole server, not only in this folder.\n"
        )
        self._create(admin["username"], SYSTEM_PROJECT_DIRNAME, "System", readme)

    def _create(self, username: str, project_dirname: str, title: str, readme: str) -> None:
        """Add project *project_dirname*, make user *username* its manager, and make its folder as a git repository.

        *readme* is the text its `README.md` starts with. InvalidOperationError for a taken dirname, or a folder of that
        name already in `projects/`.
        """
        with self.core.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM projects WHERE dirname = ?", (project_dirname,)).fetchone() is not None:
                raise InvalidOperationError(f"the folder name {project_dirname} is taken")
            sql = "INSERT INTO projects (dirname, title, created_at) VALUES (?, ?, ?)"
            conn.execute(sql, (project_dirname, title, datetime.now(UTC).isoformat(timespec="seconds")))
            sql = "INSERT INTO project_access (project_dirname, username, role) VALUES (?, ?, 'manager')"
            conn.execute(sql, (project_dirname, username))
            # Last in the transaction, so a folder that cannot be made takes the row back with it. A folder already
            # there belongs to no project, and its files must not pass to whoever asks for its name.
            path = self.core.projects_dir / project_dirname
            try:
                path.mkdir()
            except FileExistsError as e:
                raise InvalidOperationError(f"a folder named {project_dirname} already exists") from e
            try:
                (path / "README.md").write_text(readme)
                (path / "RULES.md").write_text("")  # there from the first, so the user sees in the files where the rules go
                if project_dirname == SYSTEM_PROJECT_DIRNAME:
                    (path / "SERVER-RULES.md").write_text("")
                self.write_agents_md(project_dirname)
                # `AGENTS.md` changes with the app, not with the project: in the history, every new version of the app
                # would show as a change of the project.
                (path / ".gitignore").write_text("/AGENTS.md\n.DS_Store\n")
                self.core.services.git.init(project_dirname)
            except BaseException:
                shutil.rmtree(path)  # a half-made folder would keep the dirname taken
                raise

    def list_projects(self, username: str) -> list[ProjectOverview]:
        """The projects user *username* has access to, in any role, the one where something happened last first.

        What happens in the project chat does not count. Reads `README.md` of every project from the disk, and the
        chats, the marks and the users of every project.
        """
        conn = self.core.db.conn
        sql = (
            "SELECT projects.*, role FROM projects JOIN project_access ON project_dirname = dirname"
            " WHERE username = ? ORDER BY dirname"
        )
        access_sql = "SELECT username, role FROM project_access WHERE project_dirname = ? ORDER BY username"
        role_order = list(ProjectRole)
        overviews = []
        for row in conn.execute(sql, (username,)).fetchall():
            project = Project.from_row(row)
            # `list_chats` gives the chat where something happened last first. The project chat is no content of the
            # project, so it neither shows here nor moves the project up.
            chats = [
                chat
                for chat in self.core.services.chat.list_chats(project.dirname)
                if not chat.in_trash and not chat.key.is_project_chat
            ]
            access = [(user["username"], ProjectRole(user["role"])) for user in conn.execute(access_sql, (project.dirname,))]
            overviews.append(
                ProjectOverview(
                    project=project,
                    role=ProjectRole(row["role"]),
                    description=self._read_description(self.core.projects_dir / project.dirname),
                    last_chats=[chat for chat in chats if not chat.finished][:3],
                    marks=self.core.services.chat.list_marks(project.dirname),
                    # A reversed sort keeps the order of the usernames within one role.
                    roles=dict(sorted(access, key=lambda user: role_order.index(user[1]), reverse=True)),
                    # A finished chat counts: to finish a chat does not move the project down.
                    active_at=chats[0].active_at if chats else datetime.fromisoformat(row["created_at"]),
                )
            )
        # The sort keeps the order of the rows for two projects of the same second: the one whose dirname comes first.
        return sorted(overviews, key=lambda overview: overview.active_at, reverse=True)

    @staticmethod
    def _read_description(folder: Path) -> str | None:
        """What `README.md` of the project folder *folder* says the project is: its first paragraph after the title, on one line.

        None when there is no such file, and when what follows the title is not plain text, such as a list.
        """
        try:
            with (folder / "README.md").open(encoding="utf-8", errors="replace") as file:
                lines = (line.strip() for line in file)
                first = next(filter(None, lines), "")
                if first.startswith("#"):  # the title
                    first = next(filter(None, lines), "")
                # A list, a table, a second heading or a code block starts with a sign, not with a letter.
                if not first[:1].isalnum():
                    return None
                return " ".join([first, *takewhile(bool, lines)])
        except OSError:  # no file, or no folder: the list still shows the project
            return None

    def get_project(self, project_dirname: str) -> Project:
        """Project *project_dirname*; NotFoundError for a dirname no project has."""
        row = self.core.db.conn.execute("SELECT * FROM projects WHERE dirname = ?", (project_dirname,)).fetchone()
        if row is None:
            raise NotFoundError(f"project {project_dirname} not found")
        return Project.from_row(row)

    def set_title(self, project_dirname: str, title: str) -> None:
        """Give project *project_dirname* the title *title*, with the spaces around it dropped; its `README.md` stays as it is.

        InvalidOperationError for an empty title.
        """
        title = _clean_title(title)
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE projects SET title = ? WHERE dirname = ?", (title, project_dirname))

    def set_dirname(self, project_dirname: str, new_dirname: str) -> None:
        """Give project *project_dirname* the dirname *new_dirname*, and rename its folder to it; its own dirname changes nothing.

        Every row that names the project gets the new dirname with it. The old dirname is free again at once. NotFoundError
        for a dirname no project has. InvalidOperationError for a dirname not of 1 to 64 lowercase letters, digits and
        dashes, a taken dirname, a folder of that name already in `projects/`, the system project, or while an agent
        writes in the project: its CLI works in the folder, and its thread holds the dirname.
        """
        _ensure_dirname(new_dirname)
        with self.core.db.transaction() as conn:
            project = self.get_project(project_dirname)
            if new_dirname == project.dirname:
                return
            if project.is_system:
                raise InvalidOperationError(
                    "the folder name of the system project cannot change: the app finds the project by it"
                )
            if conn.execute("SELECT 1 FROM projects WHERE dirname = ?", (new_dirname,)).fetchone() is not None:
                raise InvalidOperationError(f"the folder name {new_dirname} is taken")
            # One statement checks and sets, so no agent starts in the project between the two. `ON UPDATE CASCADE`
            # then gives the new dirname to every row that holds the old one.
            sql = (
                "UPDATE projects SET dirname = ? WHERE dirname = ? AND NOT EXISTS (SELECT 1 FROM messages"
                " WHERE project_dirname = projects.dirname AND kind = 'answer' AND finished_at IS NULL)"
                " AND NOT EXISTS (SELECT 1 FROM side_messages WHERE project_dirname = projects.dirname AND finished_at IS NULL)"
            )
            if conn.execute(sql, (new_dirname, project_dirname)).rowcount == 0:
                raise InvalidOperationError("an agent writes in the project: wait until it has finished, or stop it")
            # Last in the transaction, so a folder that cannot be renamed takes the new dirname back with it. A folder
            # already there belongs to no project: `rename` would take the place of an empty one without a word.
            path = self.core.projects_dir / new_dirname
            if path.exists():
                raise InvalidOperationError(f"a folder named {new_dirname} already exists")
            (self.core.projects_dir / project_dirname).rename(path)
        self.core.services.chat.move_unread(project_dirname, new_dirname)

    def set_default_agent(self, project_dirname: str, agent_name: str | None) -> None:
        """Name agent *agent_name* as the one the form of a new chat of project *project_dirname* starts on; None names none.

        NotFoundError for a name no agent has.
        """
        if agent_name is not None:
            self.core.services.agent.get_agent(agent_name)
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE projects SET default_agent_name = ? WHERE dirname = ?", (agent_name, project_dirname))

    def get_role(self, project_dirname: str, username: str) -> ProjectRole | None:
        """The role of user *username* in project *project_dirname*; None for a user with no access to it."""
        sql = "SELECT role FROM project_access WHERE project_dirname = ? AND username = ?"
        row = self.core.db.conn.execute(sql, (project_dirname, username)).fetchone()
        return None if row is None else ProjectRole(row["role"])

    def list_access(self, project_dirname: str) -> dict[str, ProjectRole | None]:
        """Every user of the app, by username, with their role in project *project_dirname*; None for a user with no access."""
        sql = """
            SELECT users.username, role FROM users
            LEFT JOIN project_access ON project_access.username = users.username AND project_dirname = ?
            ORDER BY users.username
        """
        rows = self.core.db.conn.execute(sql, (project_dirname,))
        return {row["username"]: None if row["role"] is None else ProjectRole(row["role"]) for row in rows}

    def set_access(self, project_dirname: str, username: str, role: str | None) -> None:
        """Give user *username* the role *role* in project *project_dirname*, one of `ProjectRole`; None takes their access away.

        The caller keeps a manager in the project. NotFoundError for an unknown user; InvalidOperationError for any
        other role.
        """
        if role is not None and role not in ProjectRole:
            raise InvalidOperationError(f"the role is one of {', '.join(ProjectRole)}, not '{role}'")
        with self.core.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is None:
                raise NotFoundError(f"user {username} not found")
            if role is None:
                conn.execute("DELETE FROM project_access WHERE project_dirname = ? AND username = ?", (project_dirname, username))
            else:
                sql = "INSERT OR REPLACE INTO project_access (project_dirname, username, role) VALUES (?, ?, ?)"
                conn.execute(sql, (project_dirname, username, role))


def _ensure_dirname(project_dirname: str) -> None:
    """InvalidOperationError unless *project_dirname* may name a project: 1 to 64 lowercase letters, digits and dashes.

    The dirname reaches the disk and the URL: this check keeps it inside `projects/` and short enough for a folder.
    """
    if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", project_dirname) is None:
        raise InvalidOperationError("a folder name is up to 64 lowercase letters, digits and dashes")


def _clean_title(title: str) -> str:
    """*title* as the title of a project, without the spaces around it; InvalidOperationError when nothing is left."""
    title = title.strip()
    if not title:
        raise InvalidOperationError("the project title is empty")
    return title
