"""The projects: creating one, finding the projects of a user, its name, slug and default agent, and who may open it."""

import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import takewhile
from pathlib import Path
from typing import override

from jinja2 import Environment

from aiwe.core.db.models import SYSTEM_PROJECT_SLUG, AccessLevel, Chat, Project
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.chat.service import ChatMark
from aiwe.core.service import Service


@dataclass(frozen=True)
class ProjectOverview:
    """A project as the list of a user's projects shows it."""

    project: Project
    level: AccessLevel  # of the user the list is for
    description: str | None  # the first paragraph of its `README.md` after the title, on one line; None = it has none
    last_chats: list[Chat]  # the chats outside the trash where something happened last, the latest first: three at most
    marks: dict[int, ChatMark]  # by chat id: the mark of each chat of the project that has one
    shared_with: list[str]  # the usernames of the other users the project is open to, sorted
    active_at: datetime  # `active_at` of the first of `last_chats`; with no such chat, when the project was created


class ProjectService(Service):
    """Owner of the `projects` and `project_access` tables, and of the project folders under the data dir's `projects/`."""

    @override
    def on_start(self) -> None:
        """Make the system project when the admin has none yet, and bring the app's files of every project folder up to date.

        A folder made by an older version of the app gets an empty `RULES.md` when it has none, and `AGENTS.md` as this
        version writes it.
        """
        self.create_system_project()
        for row in self.core.db.conn.execute("SELECT slug FROM projects").fetchall():
            folder = self.core.projects_dir / row["slug"]
            if not folder.is_dir():  # a folder deleted by hand must not keep the app from starting
                continue
            if not (folder / "RULES.md").exists():
                (folder / "RULES.md").write_text("")
            self.write_agents_md(row["slug"])

    def write_agents_md(self, project_slug: str) -> None:
        """Write `AGENTS.md`, the app's rules for agents, into the folder of project *project_slug*, unless it is current.

        The rules of the server and of the project are in it: `RULES.md` of the system project and of this one, as they
        are on the disk now. The system project gets a text of its own.
        """
        # The text is Markdown for an agent, not HTML. The block tags leave no empty lines behind.
        environment = Environment(autoescape=False, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)  # noqa: S701 -- escaping would change the rules an agent reads
        template = environment.from_string((Path(__file__).parent / "AGENTS.template.md").read_text())
        text = template.render(
            system_project=project_slug == SYSTEM_PROJECT_SLUG,
            server_rules=self._read_rules(SYSTEM_PROJECT_SLUG),
            project_rules=self._read_rules(project_slug),  # the text of the system project leaves it out
        )
        file = self.core.projects_dir / project_slug / "AGENTS.md"
        # A current file is left alone: two agents may start in a project at once, and one would read the file while
        # the other writes it.
        if not file.is_file() or file.read_text() != text:
            file.write_text(text)

    def _read_rules(self, project_slug: str) -> str:
        """The text of `RULES.md` of project *project_slug*, without the space around it; empty when it has no such file."""
        file = self.core.projects_dir / project_slug / "RULES.md"
        # An agent wrote the file. Bytes that are no UTF-8 must not fail every run, the one that repairs the file too.
        return file.read_text(encoding="utf-8", errors="replace").strip() if file.is_file() else ""

    def create_project(self, user_id: int, project_slug: str, name: str) -> None:
        """Add a project, give user *user_id* full access to it, and make its folder; the spaces around *name* are dropped.

        The folder starts as a git repository with one commit: `README.md`, `RULES.md` and `.gitignore`. `AGENTS.md`
        is there too, outside the history. InvalidOperationError for a slug not of 1 to 64 lowercase letters, digits
        and dashes, a taken slug, a folder of that name already in `projects/`, or an empty name.
        """
        _ensure_slug(project_slug)
        name = _clean_name(name)
        self._create(user_id, project_slug, name, f"# {name}\n")

    def create_system_project(self) -> None:
        """Make the system project, with full access for the admin; a no-op while the app has no admin, and once it is made.

        It is a project like any other, known by its slug. Its `RULES.md`, empty at first as in every project, holds
        the rules of the server. InvalidOperationError for a folder of that name already in `projects/`.
        """
        conn = self.core.db.conn
        admin = conn.execute("SELECT id FROM users WHERE is_admin = 1").fetchone()
        if admin is None or conn.execute("SELECT 1 FROM projects WHERE slug = ?", (SYSTEM_PROJECT_SLUG,)).fetchone() is not None:
            return
        readme = (
            "# System\n\nThe system project of this server. RULES.md holds the rules for the agents of every project."
            " An agent here may work on the whole server, not only in this folder.\n"
        )
        self._create(admin["id"], SYSTEM_PROJECT_SLUG, "System", readme)

    def _create(self, user_id: int, project_slug: str, name: str, readme: str) -> None:
        """Add project *project_slug*, give user *user_id* full access to it, and make its folder as a git repository.

        *readme* is the text its `README.md` starts with. InvalidOperationError for a taken slug, or a folder of that
        name already in `projects/`.
        """
        with self.core.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM projects WHERE slug = ?", (project_slug,)).fetchone() is not None:
                raise InvalidOperationError(f"the slug {project_slug} is taken")
            sql = "INSERT INTO projects (slug, name, created_at) VALUES (?, ?, ?) RETURNING id"
            project_id = conn.execute(sql, (project_slug, name, datetime.now(UTC).isoformat(timespec="seconds"))).fetchone()[0]
            conn.execute("INSERT INTO project_access (project_id, user_id, level) VALUES (?, ?, 'full')", (project_id, user_id))
            # Last in the transaction, so a folder that cannot be made takes the row back with it. A folder already
            # there belongs to no project, and its files must not pass to whoever asks for its name.
            path = self.core.projects_dir / project_slug
            try:
                path.mkdir()
            except FileExistsError as e:
                raise InvalidOperationError(f"a folder named {project_slug} already exists") from e
            try:
                (path / "README.md").write_text(readme)
                (path / "RULES.md").write_text("")  # there from the first, so the user sees in the files where the rules go
                self.write_agents_md(project_slug)
                # `AGENTS.md` changes with the app, not with the project: in the history, every new version of the app
                # would show as a change of the project.
                (path / ".gitignore").write_text("/AGENTS.md\n.DS_Store\n")
                self.core.services.git.init(project_slug)
            except BaseException:
                shutil.rmtree(path)  # a half-made folder would keep the slug taken
                raise

    def list_projects(self, user_id: int) -> list[ProjectOverview]:
        """The projects user *user_id* has access to, at any level, the one where something happened last first.

        Reads `README.md` of every project from the disk, and the chats, the marks and the users of every project.
        """
        conn = self.core.db.conn
        sql = "SELECT projects.*, level FROM projects JOIN project_access ON project_id = projects.id WHERE user_id = ?"
        others_sql = (
            "SELECT username FROM users JOIN project_access ON user_id = users.id"
            " WHERE project_id = ? AND user_id != ? ORDER BY username"
        )
        overviews = []
        for row in conn.execute(sql, (user_id,)).fetchall():
            project = Project.from_row(row)
            # `list_chats` gives the chat where something happened last first.
            last_chats = [chat for chat in self.core.services.chat.list_chats(project.id) if not chat.in_trash][:3]
            overviews.append(
                ProjectOverview(
                    project=project,
                    level=AccessLevel(row["level"]),
                    description=self._read_description(self.core.projects_dir / project.slug),
                    last_chats=last_chats,
                    marks=self.core.services.chat.list_marks(project.id),
                    shared_with=[other["username"] for other in conn.execute(others_sql, (project.id, user_id))],
                    active_at=last_chats[0].active_at if last_chats else datetime.fromisoformat(row["created_at"]),
                )
            )
        # Of two projects of the same second, the one made last comes first.
        return sorted(overviews, key=lambda overview: (overview.active_at, overview.project.id), reverse=True)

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

    def get_project(self, project_slug: str) -> Project:
        """Project *project_slug*; NotFoundError for a slug no project has."""
        row = self.core.db.conn.execute("SELECT * FROM projects WHERE slug = ?", (project_slug,)).fetchone()
        if row is None:
            raise NotFoundError(f"project {project_slug} not found")
        return Project.from_row(row)

    def rename_project(self, project_id: int, name: str) -> None:
        """Give the project the name *name*, with the spaces around it dropped; its `README.md` stays as it is.

        InvalidOperationError for an empty name.
        """
        name = _clean_name(name)
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))

    def set_slug(self, project_id: int, new_slug: str) -> None:
        """Give the project the slug *new_slug*, and rename its folder to it; the slug it has changes nothing.

        The old slug is free again at once. InvalidOperationError for a slug not of 1 to 64 lowercase letters, digits
        and dashes, a taken slug, a folder of that name already in `projects/`, the system project, or while an agent
        writes in the project: its CLI works in the folder.
        """
        _ensure_slug(new_slug)
        with self.core.db.transaction() as conn:
            project = Project.from_row(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
            if new_slug == project.slug:
                return
            if project.is_system:
                raise InvalidOperationError("the slug of the system project cannot change: the app finds the project by it")
            if conn.execute("SELECT 1 FROM projects WHERE slug = ?", (new_slug,)).fetchone() is not None:
                raise InvalidOperationError(f"the slug {new_slug} is taken")
            # One statement checks and sets, so no agent starts in the project between the two.
            sql = (
                "UPDATE projects SET slug = ? WHERE id = ? AND NOT EXISTS (SELECT 1 FROM messages JOIN chats"
                " ON chats.id = chat_id WHERE chats.project_id = projects.id AND kind = 'answer' AND finished_at IS NULL)"
            )
            if conn.execute(sql, (new_slug, project_id)).rowcount == 0:
                raise InvalidOperationError("an agent writes in the project: wait until it has finished, or stop it")
            # Last in the transaction, so a folder that cannot be renamed takes the new slug back with it. A folder
            # already there belongs to no project: `rename` would take the place of an empty one without a word.
            path = self.core.projects_dir / new_slug
            if path.exists():
                raise InvalidOperationError(f"a folder named {new_slug} already exists")
            (self.core.projects_dir / project.slug).rename(path)

    def set_default_agent(self, project_id: int, agent_id: int | None) -> None:
        """Name agent *agent_id* as the one the form of a new chat of the project starts on; None names none.

        NotFoundError for an id no agent has.
        """
        if agent_id is not None:
            self.core.services.agent.get_agent(agent_id)
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE projects SET default_agent_id = ? WHERE id = ?", (agent_id, project_id))

    def get_access(self, project_id: int, user_id: int) -> AccessLevel | None:
        """The level of user *user_id* in the project; None for a user with no access to it."""
        sql = "SELECT level FROM project_access WHERE project_id = ? AND user_id = ?"
        row = self.core.db.conn.execute(sql, (project_id, user_id)).fetchone()
        return None if row is None else AccessLevel(row["level"])

    def list_access(self, project_id: int) -> dict[str, AccessLevel | None]:
        """Every user of the app, by username, with their level in the project; None for a user with no access to it."""
        sql = """
            SELECT username, level FROM users
            LEFT JOIN project_access ON user_id = users.id AND project_id = ?
            ORDER BY username
        """
        rows = self.core.db.conn.execute(sql, (project_id,))
        return {row["username"]: None if row["level"] is None else AccessLevel(row["level"]) for row in rows}

    def set_access(self, project_id: int, username: str, level: str | None) -> None:
        """Give user *username* the level *level* in the project: `read`, `propose` or `full`; None takes their access away.

        The caller keeps a user with full access in the project. NotFoundError for an unknown user;
        InvalidOperationError for any other level.
        """
        if level is not None and level not in AccessLevel:
            raise InvalidOperationError(f"the level {level} is not read, propose or full")
        with self.core.db.transaction() as conn:
            row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if row is None:
                raise NotFoundError(f"user {username} not found")
            if level is None:
                conn.execute("DELETE FROM project_access WHERE project_id = ? AND user_id = ?", (project_id, row["id"]))
            else:
                sql = "INSERT OR REPLACE INTO project_access (project_id, user_id, level) VALUES (?, ?, ?)"
                conn.execute(sql, (project_id, row["id"], level))


def _ensure_slug(project_slug: str) -> None:
    """InvalidOperationError unless *project_slug* may be the slug of a project: 1 to 64 lowercase letters, digits and dashes.

    The slug reaches the disk and the URL: this check keeps it inside `projects/` and short enough for a folder.
    """
    if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", project_slug) is None:
        raise InvalidOperationError("a slug is up to 64 lowercase letters, digits and dashes")


def _clean_name(name: str) -> str:
    """*name* as the name of a project, without the spaces around it; InvalidOperationError when nothing is left."""
    name = name.strip()
    if not name:
        raise InvalidOperationError("the project name is empty")
    return name
