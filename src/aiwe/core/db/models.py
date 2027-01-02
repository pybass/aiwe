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

    username: str  # the key; for sign-in and URLs: lowercase letters, digits and dashes
    is_admin: bool
    can_create_projects: bool  # set by the admin; False = works only in the projects opened to them

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The user in a row of `users`; the password hash of the row is left out."""
        return cls(
            username=row["username"],
            is_admin=bool(row["is_admin"]),
            can_create_projects=bool(row["can_create_projects"]),
        )


# The dirname of the system project: the app makes it for the admin, and takes the rules of the server from it.
SYSTEM_PROJECT_DIRNAME = "system"


@dataclass(frozen=True)
class Project:
    """One topic of work: a row in `projects`, and the folder `projects/<dirname>/` of the data dir that holds its files.

    The row is the truth: a folder with no row is not a project.
    """

    dirname: str  # the key; the folder name and the URL: 1 to 64 lowercase letters, digits and dashes; a user may change it
    title: str  # what people see: any text, not unique
    default_agent_name: str | None  # the agent the form of a new chat starts on; None = the default agent of the app

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The project in a row of `projects`."""
        return cls(dirname=row["dirname"], title=row["title"], default_agent_name=row["default_agent_name"])

    @property
    def is_system(self) -> bool:
        """Whether this is the system project: the app finds it by its dirname, so that dirname never changes."""
        return self.dirname == SYSTEM_PROJECT_DIRNAME


class ProjectRole(StrEnum):
    """What a user may do in a project: the `role` of a row in `project_access`."""

    READER = "reader"  # sees the chats, the files and the proposals
    PROPOSER = "proposer"  # also creates chats, names a chat that has no title, writes proposals, changes and deletes their own
    WRITER = "writer"  # writes to the agents open to them, sends and declines proposals, stops agents, renames, pins and
    # finishes chats, sets the model of a chat, deletes files and side chats, clears the marks of new answers; writes no proposal
    MANAGER = "manager"  # also changes who has access, the title, the dirname, the models and the default agent of
    # the project, puts chats in the trash and takes them back, and alone writes in the project chat

    def covers(self, need: ProjectRole) -> bool:
        """Whether a user in this role may do what needs the role *need*: each role may do what the one before may.

        The one exception is not here: only a proposer writes proposals.
        """
        roles = list(ProjectRole)
        return roles.index(self) >= roles.index(need)


class AgentKind(StrEnum):
    """What an agent runs on: a CLI on the server."""

    CLAUDE_CLI = "claude-cli"
    CODEX_CLI = "codex-cli"


@dataclass(frozen=True)
class Agent:
    """One login to an AI source, added by the admin: a row in `agents`. Only the users it is open to write to it."""

    # The key; what people see, and what an agent asks another agent by: lowercase letters, digits and dashes. The
    # admin may change it.
    name: str
    kind: AgentKind
    options: dict[str, str]  # what the kind takes, such as `home_dir` of a CLI; the code that runs the kind names the keys
    is_default: bool  # the default agent of the app: a new chat starts on it in a project that names none; one agent has it

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The agent in a row of `agents`, with the text of its options parsed."""
        return cls(
            name=row["name"],
            kind=AgentKind(row["kind"]),
            options=cls.parse_options(row["options"]),
            is_default=bool(row["is_default"]),
        )

    @staticmethod
    def parse_options(text: str) -> dict[str, str]:
        """The options written one per line as `key=value`, without the spaces around a key and a value.

        A value may hold any character but a line break. ValueError for a line with no `=` or no key, and for a key
        given twice.
        """
        options: dict[str, str] = {}
        for line in filter(None, map(str.strip, text.splitlines())):
            key, equals, value = line.partition("=")
            key = key.strip()
            if not equals or not key:
                raise ValueError(f"{line} is not an option: write key=value")
            if key in options:
                raise ValueError(f"the option {key} is given twice")
            options[key] = value.strip()
        return options


@dataclass(frozen=True)
class TaskweAgent:
    """What answers a user in taskwe: a row in `taskwe_agents`. The admin sets it, and the agent is open to the user."""

    username: str  # the key; the same name in both apps
    agent_name: str
    model: str  # a model name from the list of the agent's CLI, which may no longer offer it
    effort: str | None  # an effort level of the model; None = it has none

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The setting in a row of `taskwe_agents`."""
        return cls(username=row["username"], agent_name=row["agent_name"], model=row["model"], effort=row["effort"])


@dataclass(frozen=True)
class ChatKey:
    """What names a chat: its project, and its number there."""

    project_dirname: str
    chat_number: int  # 1 for the first chat of the project, 0 for its project chat; never changes

    @property
    def is_project_chat(self) -> bool:
        """Whether this is chat 0, the project chat: every project has it, for work on the project itself.

        It is stored with its first message, as any chat. It has no title, is never finished, never goes to the trash,
        and only a manager writes there.
        """
        return self.chat_number == 0


@dataclass(frozen=True)
class MessageKey:
    """What names a message: its chat, and its number there."""

    project_dirname: str
    chat_number: int
    message_number: int  # 1 for the first message of the chat, whatever its kind; gives the order there; never changes

    @property
    def chat_key(self) -> ChatKey:
        """The key of the chat the message is in."""
        return ChatKey(self.project_dirname, self.chat_number)


@dataclass(frozen=True)
class ProposalKey:
    """What names a proposal: its chat, and its number there."""

    project_dirname: str
    chat_number: int
    proposal_number: int  # 1 for the first proposal written in the chat; never given again after a delete

    @property
    def chat_key(self) -> ChatKey:
        """The key of the chat the proposal waits in."""
        return ChatKey(self.project_dirname, self.chat_number)


@dataclass(frozen=True)
class SideChatKey:
    """What names a side chat: its main chat, and its number there."""

    project_dirname: str
    chat_number: int  # the main chat
    side_chat_number: int  # 1 for the first side chat of the main chat; never changes

    @property
    def chat_key(self) -> ChatKey:
        """The key of the main chat."""
        return ChatKey(self.project_dirname, self.chat_number)


@dataclass(frozen=True)
class SideMessageKey:
    """What names a message of a side chat, with the answer to it: the side chat, and its number there."""

    project_dirname: str
    chat_number: int
    side_chat_number: int
    side_message_number: int  # 1 for the first message of the side chat; never changes

    @property
    def side_chat_key(self) -> SideChatKey:
        """The key of the side chat the message is in."""
        return SideChatKey(self.project_dirname, self.chat_number, self.side_chat_number)


@dataclass(frozen=True)
class Chat:
    """A named line of work in a project: a row in `chats`."""

    project_dirname: str
    chat_number: int
    title: str  # any text on one line, not unique; empty until an agent or the user names the chat, always in chat 0
    in_trash: bool  # the user put it in the trash: nobody writes there, and the search of an agent skips its text file
    pinned: bool  # a list of chats sets it over the others; never in the trash or finished
    finished: bool  # its matter is settled: a list sets it apart from the open chats; a chat in the trash keeps it
    created_at: datetime
    # Not in the row: when something last happened in the chat. A message was sent there, an answer ended, or a
    # proposal that still waits was written; for a chat with none of these, it was created.
    active_at: datetime

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The chat in a row of `chats` that also holds `active_at`, which the table does not."""
        return cls(
            project_dirname=row["project_dirname"],
            chat_number=row["chat_number"],
            title=row["title"],
            in_trash=bool(row["in_trash"]),
            pinned=bool(row["pinned"]),
            finished=bool(row["finished"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            active_at=datetime.fromisoformat(row["active_at"]),
        )

    @property
    def key(self) -> ChatKey:
        """The key of the chat."""
        return ChatKey(self.project_dirname, self.chat_number)

    @property
    def shown_title(self) -> str:
        """The title as people and agents read it: `Project` for the project chat, `Untitled` for a chat with none."""
        if self.key.is_project_chat:
            return "Project"
        return self.title or "Untitled"


@dataclass(frozen=True)
class UserMessage:
    """What the user wrote to an agent: a row in `messages` of kind `user`."""

    kind: ClassVar[str] = "user"

    project_dirname: str
    chat_number: int
    message_number: int
    username: str | None  # the user who wrote it; None = the user was deleted since
    # The answer, in the same chat, an agent was writing, or was to write next, when the user sent this message to that
    # agent. The agent got it in the same run, and that answer answers it too. None = the message started an answer of its own.
    added_to_message_number: int | None
    text: str
    # The files the user sent with it: their paths from the project folder, in `.aiwe/uploads/`, as they were then. An
    # agent may have moved a file since.
    attachments: list[str]
    created_at: datetime

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The message in a row of `messages` of kind `user`."""
        return cls(
            project_dirname=row["project_dirname"],
            chat_number=row["chat_number"],
            message_number=row["message_number"],
            username=row["username"],
            added_to_message_number=row["added_to_message_number"],
            text=row["text"],
            attachments=json.loads(row["attachments"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    @property
    def key(self) -> MessageKey:
        """The key of the message."""
        return MessageKey(self.project_dirname, self.chat_number, self.message_number)


class AnswerStatus(StrEnum):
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

    An answer to the user has `reply_to_message_number`. An answer to an agent that asked has
    `asked_by_message_number` and `question` in its place. Both name a message of the same chat.
    """

    kind: ClassVar[str] = "answer"

    project_dirname: str
    chat_number: int
    message_number: int
    reply_to_message_number: int | None  # the message of the user it answers
    # The answer to the user whose agent asked the question, while it wrote that answer. The chat shows the question
    # and this answer folded in that answer.
    asked_by_message_number: int | None
    question: str | None  # what the asking agent asked; None = an answer to the user
    agent_name: str  # the agent that writes it
    # What the agent writes it with: a model from the list of its CLI, and one of that model's effort levels, as set
    # for the chat when the agent was picked or asked. None = the CLI chose.
    model: str | None
    effort: str | None
    error: str | None  # why it failed; None = the answer is still `writing`, or it is done
    # The id of the agent's own session the answer was written in, such as the session of a CLI. The agent's next
    # answer in the chat resumes it, so the agent remembers the chat. None = the agent named none.
    agent_session_id: str | None
    finished_at: datetime | None  # when the agent ended, with the answer done or failed; None while `writing`
    # None while `writing`: the agent writes it, or it waits for its agent. A failed answer keeps the part the agent
    # finished: None when it finished none.
    text: str | None
    created_at: datetime  # when the agent started; until then, when it was picked or asked
    # What changed in the project folder while the agent wrote: the files of the commit made when the answer ended.
    # Empty while the agent writes, for an answer to a question, and when nothing changed.
    changed_files: list[FileChange]

    @property
    def key(self) -> MessageKey:
        """The key of the answer."""
        return MessageKey(self.project_dirname, self.chat_number, self.message_number)

    @property
    def chat_key(self) -> ChatKey:
        """The key of the chat the answer is in."""
        return ChatKey(self.project_dirname, self.chat_number)

    @property
    def status(self) -> AnswerStatus:
        """`writing` until the agent ended; then `failed` when the answer has an error, else `done`."""
        if self.finished_at is None:
            return AnswerStatus.WRITING
        return AnswerStatus.DONE if self.error is None else AnswerStatus.FAILED

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The answer in a row of `messages` of kind `answer`."""
        return cls(
            project_dirname=row["project_dirname"],
            chat_number=row["chat_number"],
            message_number=row["message_number"],
            reply_to_message_number=row["reply_to_message_number"],
            asked_by_message_number=row["asked_by_message_number"],
            question=row["question"],
            agent_name=row["agent_name"],
            model=row["model"],
            effort=row["effort"],
            error=row["error"],
            agent_session_id=row["agent_session_id"],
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

    project_dirname: str
    chat_number: int  # the chat it waits in
    proposal_number: int  # never given again after a delete, so a stale page cannot name another proposal
    username: str  # the user who wrote it
    text: str  # as its author left it; the sender may change it before sending
    attachments: list[str]  # the paths of its files in `.aiwe/uploads/`, in the form a message keeps them
    created_at: datetime

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The proposal in a row of `proposals`."""
        return cls(
            project_dirname=row["project_dirname"],
            chat_number=row["chat_number"],
            proposal_number=row["proposal_number"],
            username=row["username"],
            text=row["text"],
            attachments=json.loads(row["attachments"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    @property
    def key(self) -> ProposalKey:
        """The key of the proposal."""
        return ProposalKey(self.project_dirname, self.chat_number, self.proposal_number)

    @property
    def chat_key(self) -> ChatKey:
        """The key of the chat the proposal waits in."""
        return ChatKey(self.project_dirname, self.chat_number)


class SideChatCommand(StrEnum):
    """What a user may run on a chat, as `/<command>` in its form: each opens a side chat."""

    ASK = "ask"  # the agent answers a question of the user that came up in the chat and need not be about it
    SUMMARY = "summary"  # the agent tells in short what the chat is about
    WRAPUP = "wrapup"  # the agent proposes what to save to files and what to clean up, before the chat is finished


@dataclass(frozen=True)
class SideChat:
    """A talk with one agent beside a chat, its main chat, and apart from it: a row in `side_chats`."""

    project_dirname: str
    chat_number: int  # the main chat
    side_chat_number: int
    command: SideChatCommand  # what opened it
    agent_name: str  # the one agent that writes there
    agent_session_id: str | None  # the agent's own session there, which its next answer resumes; None until a run named one
    created_at: datetime
    # Not in the row: the text of its first message, what the user wrote after the command. Empty for the command alone.
    first_text: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The side chat in a row of `side_chats` that also holds `first_text`, which the table does not."""
        return cls(
            project_dirname=row["project_dirname"],
            chat_number=row["chat_number"],
            side_chat_number=row["side_chat_number"],
            command=SideChatCommand(row["command"]),
            agent_name=row["agent_name"],
            agent_session_id=row["agent_session_id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            first_text=row["first_text"],
        )

    @property
    def key(self) -> SideChatKey:
        """The key of the side chat."""
        return SideChatKey(self.project_dirname, self.chat_number, self.side_chat_number)

    @property
    def shown_title(self) -> str:
        """What the user wrote to open it, as people read it: `/summary only the prices`. It may have several lines."""
        return f"/{self.command} {self.first_text}".strip()


@dataclass(frozen=True)
class SideMessage:
    """A message of a user in a side chat, with the answer of its agent: a row in `side_messages`."""

    project_dirname: str
    chat_number: int
    side_chat_number: int
    side_message_number: int
    username: str | None  # the user who wrote it; None = the user was deleted since
    text: str  # in the first message what the user wrote after the command, which may be empty
    # What the agent writes the answer with, as set for the main chat when the message was sent. None = the CLI chose.
    model: str | None
    effort: str | None
    answer: str | None  # None while `writing`; a failed one keeps the part the agent finished, None when it finished none
    error: str | None  # why the answer failed; None = it is still `writing`, or it is done
    created_at: datetime  # when the message was sent
    finished_at: datetime | None  # when the agent ended; None while `writing`

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        """The message in a row of `side_messages`."""
        return cls(
            project_dirname=row["project_dirname"],
            chat_number=row["chat_number"],
            side_chat_number=row["side_chat_number"],
            side_message_number=row["side_message_number"],
            username=row["username"],
            text=row["text"],
            model=row["model"],
            effort=row["effort"],
            answer=row["answer"],
            error=row["error"],
            created_at=datetime.fromisoformat(row["created_at"]),
            finished_at=None if row["finished_at"] is None else datetime.fromisoformat(row["finished_at"]),
        )

    @property
    def key(self) -> SideMessageKey:
        """The key of the message."""
        return SideMessageKey(self.project_dirname, self.chat_number, self.side_chat_number, self.side_message_number)

    @property
    def status(self) -> AnswerStatus:
        """Where the agent is with the answer: `writing` until it ended, then `failed` with an error, else `done`."""
        if self.finished_at is None:
            return AnswerStatus.WRITING
        return AnswerStatus.DONE if self.error is None else AnswerStatus.FAILED
