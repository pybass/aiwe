"""The chats of a project: creating one, giving it a title, its way to the trash and back, and their list with its marks."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from aiwe.core.db.models import Chat
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core

# The row of a chat with what `Chat.from_row` reads beside it: the slug of its project, and `active_at`. The latest of
# three times: a message, a proposal that waits, the creation. Each is given the creation when it has none: `max` of
# several values is NULL when one of them is.
_SELECT = (
    "SELECT chats.*, projects.slug AS project_slug, max("
    " coalesce((SELECT max(coalesce(finished_at, created_at)) FROM messages WHERE chat_id = chats.id), chats.created_at),"
    " coalesce((SELECT max(created_at) FROM proposals WHERE chat_id = chats.id), chats.created_at)"
    ") AS active_at FROM chats JOIN projects ON projects.id = chats.project_id"
)


class ChatMark(StrEnum):
    """What a list of chats tells of a chat beside its title; a chat with nothing to tell has no mark."""

    WORKING = "working"  # an agent writes an answer there now
    PROPOSAL = "proposal"  # a proposal waits there
    NEW = "new"  # an answer to the user ended there, and no user has opened the chat since
    FAILED = "failed"  # the same, and the answer that ended last failed or was stopped


class ChatService(Service):
    """Owner of the `chats` table, and of the unread chats, which it keeps in memory."""

    def __init__(self, core: Core) -> None:
        super().__init__(core)
        # The ids of the chats where an answer to the user ended and no user has opened the chat since. A restart of
        # the app forgets them. No lock: the threads of the agents and of the requests each make one call of the set.
        self._unread: set[int] = set()

    def create_chat(self, project_id: int) -> Chat:
        """Add a chat with no title to the project: the first agent that answers in it names it.

        Only for the transaction that stores the first message or the first proposal of the chat: no chat is left empty.
        """
        with self.core.db.transaction() as conn:
            sql = "INSERT INTO chats (project_id, title, created_at) VALUES (?, '', ?) RETURNING id"
            chat_id = int(conn.execute(sql, (project_id, datetime.now(UTC).isoformat(timespec="seconds"))).fetchone()[0])
        return self.get_chat(chat_id)

    def rename_chat(self, chat_id: int, title: str) -> None:
        """Give the chat the title *title*, whatever title it has, and write its text file again: the title is in it.

        For the user. The title is stored as `_one_line` gives it. NotFoundError for an id no chat has;
        InvalidOperationError for an empty title.
        """
        title = _one_line(title)
        with self.core.db.transaction() as conn:
            if conn.execute("UPDATE chats SET title = ? WHERE id = ?", (title, chat_id)).rowcount == 0:
                raise NotFoundError(f"chat {chat_id} not found")
        self.core.services.message.write_chat_file(chat_id)

    def name_chat(self, chat_id: int, title: str) -> None:
        """Give the chat its first title, *title*, stored as `_one_line` gives it.

        For an agent: it names a chat once, and after that only the user changes the title. The text file of the chat
        gets the title when the answer of the agent ends. InvalidOperationError for an empty title, and for a chat
        that has a title or an id no chat has.
        """
        title = _one_line(title)
        with self.core.db.transaction() as conn:
            if conn.execute("UPDATE chats SET title = ? WHERE id = ? AND title = ''", (title, chat_id)).rowcount == 0:
                raise InvalidOperationError("the chat has a title: only the user changes it")

    def trash_chat(self, chat_id: int) -> None:
        """Put the chat in the trash, and its text file with it: nobody writes there, and the search of an agent skips it.

        The chat is unread no more. A chat already in the trash stays there. NotFoundError for an id no chat has;
        InvalidOperationError while an agent writes in the chat.
        """
        with self.core.db.transaction() as conn:
            # One statement checks and sets, so no agent starts in the chat between the two.
            sql = (
                "UPDATE chats SET in_trash = 1 WHERE id = ? AND NOT EXISTS"
                " (SELECT 1 FROM messages WHERE chat_id = chats.id AND kind = 'answer' AND finished_at IS NULL)"
            )
            if conn.execute(sql, (chat_id,)).rowcount == 0:
                self.get_chat(chat_id)  # NotFoundError for an id no chat has
                raise InvalidOperationError("an agent writes in the chat: wait until it has finished, or stop it")
        self._unread.discard(chat_id)
        self.core.services.message.write_chat_file(chat_id)

    def restore_chat(self, chat_id: int) -> None:
        """Take the chat out of the trash, and its text file with it. NotFoundError for an id no chat has."""
        with self.core.db.transaction() as conn:
            if conn.execute("UPDATE chats SET in_trash = 0 WHERE id = ?", (chat_id,)).rowcount == 0:
                raise NotFoundError(f"chat {chat_id} not found")
        self.core.services.message.write_chat_file(chat_id)

    def list_chats(self, project_id: int) -> list[Chat]:
        """The chats of the project, those in the trash too, the one where something happened last first: by `active_at`."""
        sql = f"{_SELECT} WHERE chats.project_id = ? ORDER BY active_at DESC, chats.id DESC"
        return [Chat.from_row(row) for row in self.core.db.conn.execute(sql, (project_id,))]

    def list_marks(self, project_id: int) -> dict[int, ChatMark]:
        """The mark of each chat of the project that has one, by chat id.

        `working` while an agent writes in the chat. Else `proposal` while a proposal waits there, unless the chat is
        in the trash. An unread chat is else `new` or `failed`, by the answer to the user that ended last there.
        """
        # The kind is named: a message of the user has no `finished_at` either.
        sql = (
            "SELECT id,"
            " EXISTS (SELECT 1 FROM messages WHERE chat_id = chats.id AND kind = 'answer' AND finished_at IS NULL) AS working,"
            " NOT in_trash AND EXISTS (SELECT 1 FROM proposals WHERE chat_id = chats.id) AS proposal,"
            " (SELECT error IS NOT NULL FROM messages WHERE chat_id = chats.id AND reply_to_id IS NOT NULL"
            " AND finished_at IS NOT NULL ORDER BY finished_at DESC, id DESC LIMIT 1) AS failed"
            " FROM chats WHERE project_id = ?"
        )
        marks = {}
        for row in self.core.db.conn.execute(sql, (project_id,)):
            if row["working"]:
                marks[row["id"]] = ChatMark.WORKING
            elif row["proposal"]:
                marks[row["id"]] = ChatMark.PROPOSAL
            elif row["id"] in self._unread:
                marks[row["id"]] = ChatMark.FAILED if row["failed"] else ChatMark.NEW
        return marks

    def mark_unread(self, chat_id: int) -> None:
        """Record that an answer to the user ended in the chat: the chat is unread until `mark_read`."""
        self._unread.add(chat_id)

    def mark_read(self, chat_id: int) -> None:
        """Record that a user saw the answers of the chat: it is unread no more, until the next answer ends there."""
        self._unread.discard(chat_id)

    def get_chat(self, chat_id: int) -> Chat:
        """Chat *chat_id*, with the slug of its project; NotFoundError for an id no chat has."""
        row = self.core.db.conn.execute(f"{_SELECT} WHERE chats.id = ?", (chat_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"chat {chat_id} not found")
        return Chat.from_row(row)


def _one_line(title: str) -> str:
    """The title *title* as it is stored: every run of spaces and line breaks is one space, with none at the ends.

    The title is one line in the text file of the chat and in a commit. InvalidOperationError for an empty title.
    """
    title = " ".join(title.split())
    if not title:
        raise InvalidOperationError("the chat title is empty")
    return title
