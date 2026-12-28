"""The chats of a project: creating one, its title, pin and finish, its way to the trash, and their list with its marks."""

from dataclasses import astuple
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from aiwe.core.db.models import Chat, ChatKey
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core

# The row of a chat with what `Chat.from_row` reads beside it: `active_at`. The latest of three times: a message, a
# proposal that waits, the creation. Each is given the creation when it has none: `max` of several values is NULL when
# one of them is.
_SELECT = (
    "SELECT chats.*, max("
    " coalesce((SELECT max(coalesce(finished_at, created_at)) FROM messages"
    " WHERE project_dirname = chats.project_dirname AND chat_number = chats.chat_number), chats.created_at),"
    " coalesce((SELECT max(created_at) FROM proposals"
    " WHERE project_dirname = chats.project_dirname AND chat_number = chats.chat_number), chats.created_at)"
    ") AS active_at FROM chats"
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
        # The chats where an answer to the user ended and no user has opened the chat since. A finish and the trash take a
        # chat out too. A restart of the app forgets them. No lock: the threads of the agents and of the requests each make
        # one call of the set.
        self._unread: set[ChatKey] = set()

    def create_chat(self, project_dirname: str) -> ChatKey:
        """Add a chat to project *project_dirname* and return its key.

        The chat has no title: the first agent that answers in it gives it one. It gets the next number of the project.
        Only for the transaction that stores the first message or the first proposal of the chat: no chat is left
        empty. NotFoundError for a dirname no project has.
        """
        self.core.services.project.get_project(project_dirname)
        with self.core.db.transaction() as conn:
            sql = (
                "INSERT INTO chats (project_dirname, chat_number, title, created_at)"
                " SELECT ?, coalesce(max(chat_number), 0) + 1, '', ? FROM chats WHERE project_dirname = ? RETURNING chat_number"
            )
            now = datetime.now(UTC).isoformat(timespec="seconds")
            return ChatKey(project_dirname, int(conn.execute(sql, (project_dirname, now, project_dirname)).fetchone()[0]))

    def create_project_chat(self, project_dirname: str) -> ChatKey:
        """Store chat 0, the project chat, of project *project_dirname* unless it is there, and return its key.

        Only for the transaction that stores a message of the chat: the first one stores the chat. Of two first
        messages sent at once, the later one finds the chat. NotFoundError for a dirname no project has.
        """
        self.core.services.project.get_project(project_dirname)
        with self.core.db.transaction() as conn:
            sql = (
                "INSERT INTO chats (project_dirname, chat_number, title, created_at) VALUES (?, 0, '', ?)"
                " ON CONFLICT (project_dirname, chat_number) DO NOTHING"
            )
            conn.execute(sql, (project_dirname, datetime.now(UTC).isoformat(timespec="seconds")))
        return ChatKey(project_dirname, 0)

    def set_chat_title(self, chat_key: ChatKey, title: str) -> None:
        """Give the chat the title *title*, whatever title it has, and write its text file again: the title is in it.

        For the user. The title is stored as `_one_line` gives it. NotFoundError for a key no chat has;
        InvalidOperationError for an empty title, and for the project chat, which has none.
        """
        if chat_key.is_project_chat:
            raise InvalidOperationError("the project chat has no title")
        title = _one_line(title)
        with self.core.db.transaction() as conn:
            sql = "UPDATE chats SET title = ? WHERE project_dirname = ? AND chat_number = ?"
            if conn.execute(sql, (title, *astuple(chat_key))).rowcount == 0:
                raise NotFoundError(f"chat {chat_key.chat_number} not found")
        self.core.services.message.write_chat_file(chat_key)

    def title_chat(self, chat_key: ChatKey, title: str) -> None:
        """Give the chat its first title, *title*, stored as `_one_line` gives it.

        For an agent: it titles a chat once, and after that only the user changes the title. The text file of the chat
        gets the title when the answer of the agent ends. InvalidOperationError for an empty title, and for a chat
        that has a title, the project chat, or a key no chat has.
        """
        if chat_key.is_project_chat:
            raise InvalidOperationError("the project chat has no title")
        title = _one_line(title)
        with self.core.db.transaction() as conn:
            sql = "UPDATE chats SET title = ? WHERE project_dirname = ? AND chat_number = ? AND title = ''"
            if conn.execute(sql, (title, *astuple(chat_key))).rowcount == 0:
                raise InvalidOperationError("the chat has a title: only the user changes it")

    def trash_chat(self, chat_key: ChatKey) -> None:
        """Put the chat in the trash, and its text file with it: nobody writes there, and the search of an agent skips it.

        The chat is unread no more, and loses its pin. A chat already in the trash stays there. NotFoundError for a key
        no chat has; InvalidOperationError for the project chat, and while an agent writes in the chat or in a side chat
        of it.
        """
        if chat_key.is_project_chat:
            raise InvalidOperationError("the project chat cannot go to the trash")
        with self.core.db.transaction() as conn:
            # One statement checks and sets, so no agent starts in the chat between the two.
            sql = (
                "UPDATE chats SET in_trash = 1, pinned = 0 WHERE project_dirname = ? AND chat_number = ?"
                " AND NOT EXISTS (SELECT 1 FROM messages"
                " WHERE project_dirname = chats.project_dirname AND chat_number = chats.chat_number"
                " AND kind = 'answer' AND finished_at IS NULL)"
                " AND NOT EXISTS (SELECT 1 FROM side_messages"
                " WHERE project_dirname = chats.project_dirname AND chat_number = chats.chat_number AND finished_at IS NULL)"
            )
            if conn.execute(sql, astuple(chat_key)).rowcount == 0:
                self.get_chat(chat_key)  # NotFoundError for a key no chat has
                raise InvalidOperationError(
                    "an agent writes in the chat or in a side chat of it: wait until it has finished, or stop it"
                )
        self._unread.discard(chat_key)
        self.core.services.message.write_chat_file(chat_key)

    def restore_chat(self, chat_key: ChatKey) -> None:
        """Take the chat out of the trash, and its text file with it: finished when it was finished before.

        NotFoundError for a key no chat has.
        """
        with self.core.db.transaction() as conn:
            sql = "UPDATE chats SET in_trash = 0 WHERE project_dirname = ? AND chat_number = ?"
            if conn.execute(sql, astuple(chat_key)).rowcount == 0:
                raise NotFoundError(f"chat {chat_key.chat_number} not found")
        self.core.services.message.write_chat_file(chat_key)

    def pin_chat(self, chat_key: ChatKey) -> None:
        """Pin the chat, so a list of chats sets it over the others. A pinned chat stays pinned.

        NotFoundError for a key no chat has; InvalidOperationError for the project chat, and for a chat in the trash or
        a finished one.
        """
        if chat_key.is_project_chat:
            raise InvalidOperationError("the project chat stands over the list already")
        with self.core.db.transaction() as conn:
            chat = self.get_chat(chat_key)
            if chat.in_trash:
                raise InvalidOperationError("the chat is in the trash: restore it first")
            if chat.finished:
                raise InvalidOperationError("the chat is finished: reopen it first")
            conn.execute("UPDATE chats SET pinned = 1 WHERE project_dirname = ? AND chat_number = ?", astuple(chat_key))

    def unpin_chat(self, chat_key: ChatKey) -> None:
        """Unpin the chat: it goes back to its place in a list of chats. A chat not pinned stays as it is.

        NotFoundError for a key no chat has; InvalidOperationError for the project chat, which is never pinned.
        """
        if chat_key.is_project_chat:
            raise InvalidOperationError("the project chat is never pinned")
        with self.core.db.transaction() as conn:
            sql = "UPDATE chats SET pinned = 0 WHERE project_dirname = ? AND chat_number = ?"
            if conn.execute(sql, astuple(chat_key)).rowcount == 0:
                raise NotFoundError(f"chat {chat_key.chat_number} not found")

    def finish_chat(self, chat_key: ChatKey) -> None:
        """Finish the chat: its matter is settled, so a list of chats sets it apart from the open ones.

        The chat is unread no more, and loses its pin. A finished chat stays finished. NotFoundError for a key no chat
        has; InvalidOperationError for the project chat, for a chat in the trash, and while an agent writes or a proposal
        waits there: nobody would see the answer or the proposal.
        """
        if chat_key.is_project_chat:
            raise InvalidOperationError("the project chat is never finished")
        with self.core.db.transaction() as conn:
            if self.get_chat(chat_key).in_trash:
                raise InvalidOperationError("the chat is in the trash: restore it first")
            mark = self.list_marks(chat_key.project_dirname).get(chat_key.chat_number)
            if mark == ChatMark.WORKING:
                raise InvalidOperationError("an agent writes in the chat: wait until it has finished, or stop it")
            if mark == ChatMark.PROPOSAL:
                raise InvalidOperationError("a proposal waits in the chat: send or decline it first")
            sql = "UPDATE chats SET finished = 1, pinned = 0 WHERE project_dirname = ? AND chat_number = ?"
            conn.execute(sql, astuple(chat_key))
            # Inside the transaction: an answer that ends after it must leave the chat unread.
            self._unread.discard(chat_key)

    def reopen_chat(self, chat_key: ChatKey) -> None:
        """Make a finished chat open again. A chat that is open stays as it is.

        NotFoundError for a key no chat has; InvalidOperationError for the project chat, which is never finished, and for
        a chat in the trash.
        """
        if chat_key.is_project_chat:
            raise InvalidOperationError("the project chat is never finished")
        with self.core.db.transaction() as conn:
            if self.get_chat(chat_key).in_trash:
                raise InvalidOperationError("the chat is in the trash: restore it first")
            conn.execute("UPDATE chats SET finished = 0 WHERE project_dirname = ? AND chat_number = ?", astuple(chat_key))

    def take_proposal_number(self, chat_key: ChatKey) -> int:
        """The number for a new proposal of the chat: the last one given there plus one, which the chat then keeps.

        A finished chat is open again. Only for the transaction that stores the proposal. A number is never given twice, a
        deleted proposal's neither. NotFoundError for a key no chat has; InvalidOperationError for a chat in the trash,
        where nobody writes.
        """
        with self.core.db.transaction() as conn:
            # One statement checks and takes, so the chat does not go to the trash between the two.
            sql = (
                "UPDATE chats SET last_proposal_number = last_proposal_number + 1, finished = 0"
                " WHERE project_dirname = ? AND chat_number = ? AND NOT in_trash RETURNING last_proposal_number"
            )
            row = conn.execute(sql, astuple(chat_key)).fetchone()
            if row is None:
                self.get_chat(chat_key)  # NotFoundError for a key no chat has
                raise InvalidOperationError("the chat is in the trash: restore it first")
        return int(row["last_proposal_number"])

    def take_side_chat_number(self, chat_key: ChatKey) -> int:
        """The number for a new side chat of the chat: the last one given there plus one, which the chat then keeps.

        Only for the transaction that stores the side chat. A number is never given twice, a deleted side chat's neither.
        NotFoundError for a key no chat has.
        """
        with self.core.db.transaction() as conn:
            sql = (
                "UPDATE chats SET last_side_chat_number = last_side_chat_number + 1"
                " WHERE project_dirname = ? AND chat_number = ? RETURNING last_side_chat_number"
            )
            row = conn.execute(sql, astuple(chat_key)).fetchone()
            if row is None:
                raise NotFoundError(f"chat {chat_key.chat_number} not found")
        return int(row["last_side_chat_number"])

    def list_chats(self, project_dirname: str) -> list[Chat]:
        """Every chat of project *project_dirname*, finished or in the trash too, the one where something happened last first."""
        sql = f"{_SELECT} WHERE chats.project_dirname = ? ORDER BY active_at DESC, chats.chat_number DESC"
        return [Chat.from_row(row) for row in self.core.db.conn.execute(sql, (project_dirname,))]

    def list_marks(self, project_dirname: str) -> dict[int, ChatMark]:
        """The mark of each chat of project *project_dirname* that has one, by the number of the chat.

        `working` while an agent writes in the chat. Else `proposal` while a proposal waits there, unless the chat is
        in the trash. An unread chat is else `new` or `failed`, by the answer to the user that ended last there.
        """
        # The kind is named: a message of the user has no `finished_at` either.
        sql = (
            "SELECT chat_number,"
            " EXISTS (SELECT 1 FROM messages"
            " WHERE project_dirname = chats.project_dirname AND chat_number = chats.chat_number"
            " AND kind = 'answer' AND finished_at IS NULL) AS working,"
            " NOT in_trash AND EXISTS (SELECT 1 FROM proposals"
            " WHERE project_dirname = chats.project_dirname AND chat_number = chats.chat_number) AS proposal,"
            " (SELECT error IS NOT NULL FROM messages"
            " WHERE project_dirname = chats.project_dirname AND chat_number = chats.chat_number"
            " AND reply_to_message_number IS NOT NULL AND finished_at IS NOT NULL"
            " ORDER BY finished_at DESC, message_number DESC LIMIT 1) AS failed"
            " FROM chats WHERE project_dirname = ?"
        )
        marks = {}
        for row in self.core.db.conn.execute(sql, (project_dirname,)):
            if row["working"]:
                marks[row["chat_number"]] = ChatMark.WORKING
            elif row["proposal"]:
                marks[row["chat_number"]] = ChatMark.PROPOSAL
            elif ChatKey(project_dirname, row["chat_number"]) in self._unread:
                marks[row["chat_number"]] = ChatMark.FAILED if row["failed"] else ChatMark.NEW
        return marks

    def mark_unread(self, chat_key: ChatKey) -> None:
        """Record that an answer to the user ended in the chat: the chat is unread until `mark_read`, a finish or the trash."""
        self._unread.add(chat_key)

    def mark_read(self, chat_key: ChatKey) -> None:
        """Record that a user saw the answers of the chat: it is unread no more, until the next answer ends there."""
        self._unread.discard(chat_key)

    def move_unread(self, project_dirname: str, new_dirname: str) -> None:
        """Keep the chats of project *project_dirname* unread under *new_dirname*, the dirname the project has now."""
        for chat_key in list(self._unread):  # a copy: another thread may add to the set meanwhile
            if chat_key.project_dirname == project_dirname:
                self._unread.discard(chat_key)
                self._unread.add(ChatKey(new_dirname, chat_key.chat_number))

    def get_chat(self, chat_key: ChatKey) -> Chat:
        """The chat *chat_key* names; NotFoundError for a key no chat has."""
        sql = f"{_SELECT} WHERE chats.project_dirname = ? AND chats.chat_number = ?"
        row = self.core.db.conn.execute(sql, astuple(chat_key)).fetchone()
        if row is None:
            raise NotFoundError(f"chat {chat_key.chat_number} not found")
        return Chat.from_row(row)


def _one_line(title: str) -> str:
    """The title *title* as it is stored: every run of spaces and line breaks is one space, with none at the ends.

    The title is one line in the text file of the chat and in a commit. InvalidOperationError for an empty title.
    """
    title = " ".join(title.split())
    if not title:
        raise InvalidOperationError("the chat title is empty")
    return title
