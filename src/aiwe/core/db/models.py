"""The rows of the tables as classes, with their parts and enums, in the order of the schema."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Self


@dataclass(frozen=True)
class User:
    """A family member: a row in `users`. The password hash stays in the table and is never loaded into this record."""

    id: int
    username: str  # for sign-in and URLs: lowercase letters, digits and dashes
    is_admin: bool
    can_create_projects: bool  # set by the admin; False = works only in the projects opened to them

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The user in a row of `users`; the password hash of the row is left out."""
        return cls(
            id=row["id"],
            username=row["username"],
            is_admin=bool(row["is_admin"]),
            can_create_projects=bool(row["can_create_projects"]),
        )


# The slug of the system project: the app makes it for the admin, and takes the rules of the server from it.
SYSTEM_PROJECT_SLUG = "system"


@dataclass(frozen=True)
class Project:
    """One topic of work: a row in `projects`, and the folder `projects/<slug>/` of the data dir that holds its files.

    The row is the truth: a folder with no row is not a project.
    """

    id: int
    slug: str  # the folder name and the URL: 1 to 64 lowercase letters, digits and dashes; a user may change it
    name: str  # what people see: any text, not unique
    default_agent_id: int | None  # the agent the form of a new chat starts on; None = the default agent of the app

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The project in a row of `projects`."""
        return cls(id=row["id"], slug=row["slug"], name=row["name"], default_agent_id=row["default_agent_id"])

    @property
    def is_system(self) -> bool:
        """Whether this is the system project: the app finds it by its slug, so that slug never changes."""
        return self.slug == SYSTEM_PROJECT_SLUG


class AccessLevel(StrEnum):
    """What a user may do in a project: the `level` of a row in `project_access`."""

    READ = "read"  # sees the chats, the files and the proposals
    PROPOSE = "propose"  # also creates chats, names a chat that has no title, writes proposals, changes and deletes their own
    FULL = "full"  # writes to the agents open to them, sends and declines proposals, stops agents, renames and
    # trashes chats, sets models, changes who has access; creates chats too, and writes no proposal

    def covers(self, need: AccessLevel) -> bool:
        """Whether a user at this level may do what needs the level *need*: each level may do what the one before may.

        The one exception is not here: a user with `full` writes no proposal.
        """
        levels = list(AccessLevel)
        return levels.index(self) >= levels.index(need)


class AgentKind(StrEnum):
    """What an agent runs on: a CLI on the server."""

    CLAUDE_CLI = "claude-cli"
    CODEX_CLI = "codex-cli"


@dataclass(frozen=True)
class Agent:
    """One login to an AI source, added by the admin: a row in `agents`. Only the users it is open to write to it."""

    id: int
    kind: AgentKind
    name: str  # what people see, and what an agent asks another agent by: any text, unique without regard to case
    settings: dict[str, str]  # what the kind takes, such as `home_dir` of a CLI; the code that runs the kind names the keys
    is_default: bool  # the default agent of the app: a new chat starts on it in a project that names none; one agent has it

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The agent in a row of `agents`, with the text of its settings parsed."""
        return cls(
            id=row["id"],
            kind=AgentKind(row["kind"]),
            name=row["name"],
            settings=cls.parse_settings(row["settings"]),
            is_default=bool(row["is_default"]),
        )

    @staticmethod
    def parse_settings(text: str) -> dict[str, str]:
        """The settings written one per line as `key=value`, without the spaces around a key and a value.

        A value may hold any character but a line break. ValueError for a line with no `=` or no key, and for a key
        given twice.
        """
        settings: dict[str, str] = {}
        for line in filter(None, map(str.strip, text.splitlines())):
            key, equals, value = line.partition("=")
            key = key.strip()
            if not equals or not key:
                raise ValueError(f"{line} is not a setting: write key=value")
            if key in settings:
                raise ValueError(f"the setting {key} is given twice")
            settings[key] = value.strip()
        return settings


@dataclass(frozen=True)
class Chat:
    """A named line of work in a project: a row in `chats`."""

    id: int
    project_id: int
    project_slug: str  # not in the row: the slug of the project, which names it outside core
    title: str  # any text on one line, not unique; empty until an agent or the user names the chat
    in_trash: bool  # the user put it in the trash: nobody writes there, and the search of an agent skips its text file
    created_at: datetime
    # Not in the row: when something last happened in the chat. A message was sent there, an answer ended, or a
    # proposal that still waits was written; for a chat with none of these, it was created.
    active_at: datetime

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The chat in a row of `chats` that also holds `project_slug` and `active_at`, which the table does not."""
        return cls(
            id=row["id"],
            project_id=row["project_id"],
            project_slug=row["project_slug"],
            title=row["title"],
            in_trash=bool(row["in_trash"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            active_at=datetime.fromisoformat(row["active_at"]),
        )

    @property
    def shown_title(self) -> str:
        """The title as people and agents read it: `Untitled` while the chat has none."""
        return self.title or "Untitled"


@dataclass(frozen=True)
class UserMessage:
    """What the user wrote to an agent: a row in `messages` of kind `user`.

    `user_id` of the row is not loaded into this record: no reader of a message needs its author.
    """

    kind: ClassVar[str] = "user"

    id: int
    chat_id: int
    # The answer an agent was writing when the user sent this message to that agent. The agent got it in the same run,
    # and that answer answers it too. None = the message started an answer of its own.
    added_to_id: int | None
    text: str
    # The files the user sent with it: their paths from the project folder, in `.aiwe/uploads/`, as they were then. An
    # agent may have moved a file since.
    attachments: list[str]
    created_at: datetime

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The message in a row of `messages` of kind `user`."""
        return cls(
            id=row["id"],
            chat_id=row["chat_id"],
            added_to_id=row["added_to_id"],
            text=row["text"],
            attachments=json.loads(row["attachments"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )


class MessageStatus(StrEnum):
    """Where an agent is with its answer."""

    WRITING = "writing"
    DONE = "done"
    FAILED = "failed"  # the agent broke, it was stopped, or the app stopped


class FileChangeKind(StrEnum):
    """What a commit did to a file."""

    NEW = "new"
    CHANGED = "changed"
    DELETED = "deleted"


@dataclass(frozen=True)
class FileChange:
    """One file of a commit. A moved file is two: a deleted one and a new one."""

    path: str  # from the project folder, with `/` between the parts: `recipes/menu.md`
    kind: FileChangeKind


@dataclass(frozen=True)
class Answer:
    """What an agent wrote back: a row in `messages` of kind `answer`.

    An answer to the user has `reply_to_id`. An answer to an agent that asked has `parent_answer_id` and `question` in
    its place.
    """

    kind: ClassVar[str] = "answer"

    id: int
    chat_id: int
    reply_to_id: int | None  # the message of the user it answers
    # The answer to the user whose agent asked the question, while it wrote that answer. The chat shows the question
    # and this answer folded under that answer.
    parent_answer_id: int | None
    question: str | None  # what the asking agent asked; None = an answer to the user
    agent_id: int  # the agent that writes it
    # What the agent writes it with: a model from the list of its CLI, and one of that model's effort levels, as set
    # for the chat when the agent was picked or asked. None = the CLI chose.
    model: str | None
    effort: str | None
    error: str | None  # why it failed; None = the agent still writes, or the answer is done
    # CLI agent only: the id of the CLI's own session the answer was written in. The agent's next answer in the chat
    # resumes it, so the agent remembers the chat.
    session_id: str | None
    finished_at: datetime | None  # when the agent ended, with the answer done or failed; None while it writes
    # None while the agent writes it. A failed answer keeps the part the agent finished: None when it finished none.
    text: str | None
    created_at: datetime  # when the agent was picked or asked
    # What changed in the project folder while the agent wrote: the files of the commit made when the answer ended.
    # Empty while the agent writes, for an answer to a question, and when nothing changed.
    changed_files: list[FileChange]

    @property
    def status(self) -> MessageStatus:
        """`writing` until the agent ended; then `failed` when the answer has an error, else `done`."""
        if self.finished_at is None:
            return MessageStatus.WRITING
        return MessageStatus.DONE if self.error is None else MessageStatus.FAILED

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The answer in a row of `messages` of kind `answer`."""
        return cls(
            id=row["id"],
            chat_id=row["chat_id"],
            reply_to_id=row["reply_to_id"],
            parent_answer_id=row["parent_answer_id"],
            question=row["question"],
            agent_id=row["agent_id"],
            model=row["model"],
            effort=row["effort"],
            error=row["error"],
            session_id=row["session_id"],
            finished_at=None if row["finished_at"] is None else datetime.fromisoformat(row["finished_at"]),
            text=row["text"],
            created_at=datetime.fromisoformat(row["created_at"]),
            changed_files=[
                FileChange(change["path"], FileChangeKind(change["kind"])) for change in json.loads(row["changed_files"])
            ],
        )


# One text in a chat: a row in `messages`, of the class its `kind` names.
type Message = UserMessage | Answer


def message_from_row(row: sqlite3.Row) -> Message:
    """The row of `messages` as the class of its kind."""
    match row["kind"]:
        case UserMessage.kind:
            return UserMessage.from_row(row)
        case Answer.kind:
            return Answer.from_row(row)
        case kind:
            raise ValueError(f"a message of an unknown kind {kind}")


@dataclass(frozen=True)
class Proposal:
    """A message a user wrote for another user to send: a row in `proposals`. No agent ever gets it."""

    id: int  # never reused after a delete, so a stale page cannot name another proposal
    chat_id: int  # the chat it waits in
    user_id: int  # the user who wrote it
    username: str  # not in the row: the name of that user, for a page
    text: str  # as its author left it; the sender may change it before sending
    attachments: list[str]  # the paths of its files in `.aiwe/uploads/`, in the form a message keeps them
    created_at: datetime

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The proposal in a row of `proposals` that also holds `username`, which the table does not."""
        return cls(
            id=row["id"],
            chat_id=row["chat_id"],
            user_id=row["user_id"],
            username=row["username"],
            text=row["text"],
            attachments=json.loads(row["attachments"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
