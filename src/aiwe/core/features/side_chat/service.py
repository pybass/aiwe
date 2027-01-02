"""The side chats: opening one by a command, deleting one, the messages of the user there, and the answers of its agent."""

import sqlite3
import threading
from dataclasses import astuple, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, override

from aiwe.core.db.models import ChatKey, SideChat, SideChatCommand, SideChatKey, SideMessage, SideMessageKey
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.agent.contract import AgentRunResult, AgentStep, Kill, Send
from aiwe.core.features.chat.service import ChatMark
from aiwe.core.features.side_chat.prompt import build_prompt
from aiwe.core.features.side_chat.writing import SideWriting
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core

_STOPPED = "the app stopped before the answer was done"
# The row of a side chat with what `SideChat.from_row` reads beside it: `first_text`.
_SELECT = (
    "SELECT side_chats.*, side_messages.text AS first_text FROM side_chats JOIN side_messages"
    " ON (side_messages.project_dirname, side_messages.chat_number, side_messages.side_chat_number)"
    " = (side_chats.project_dirname, side_chats.chat_number, side_chats.side_chat_number) AND side_message_number = 1"
)


class SideChatService(Service):
    """Owner of the `side_chats` and `side_messages` tables, and of the threads in which the agents write there.

    An agent writes outside any request: a call that sends a message returns at once, and the message says how the answer
    goes.
    """

    def __init__(self, core: Core) -> None:
        super().__init__(core)
        self._lock = threading.Lock()  # guards the field below
        self._writings: dict[SideMessageKey, SideWriting] = {}  # by its message: every answer that is `writing`

    @override
    def on_start(self) -> None:
        """Fail every answer a previous app left `writing`: no agent writes it."""
        with self.core.db.transaction() as conn:
            now = datetime.now(UTC).isoformat(timespec="seconds")
            conn.execute("UPDATE side_messages SET error = ?, finished_at = ? WHERE finished_at IS NULL", (_STOPPED, now))

    @override
    def on_stop(self) -> None:
        """Kill every agent that writes, then wait until its answer is stored: the database closes next."""
        with self._lock:
            writings = list(self._writings.values())
            for writing in writings:
                writing.stop(_STOPPED)
        for writing in writings:
            writing.thread.join()

    def open_side_chat(
        self, chat_key: ChatKey, username: str, command: SideChatCommand, agent_name: str, text: str
    ) -> SideChatKey:
        """Open a side chat of chat *chat_key* with *command* of user *username*, and return its key.

        *text* is what the user wrote after the command, and may be empty but for `ask`: it is the first message. Agent
        *agent_name* answers it as `send_message` says. NotFoundError for a key no chat has, or a name no agent has;
        InvalidOperationError for `ask` with no text, for a chat with no messages, or one in the trash, and for `wrapup`
        while an agent writes in the chat: the text of the chat lacks its answer, and it may still change the files to
        propose about.
        """
        if command == SideChatCommand.ASK and not text.strip():
            raise InvalidOperationError("write the question after /ask")
        # Held from the check to the start of the thread: an answer that is `writing` in the database is in `_writings`.
        with self._lock:
            with self.core.db.transaction() as conn:
                self.core.services.agent.get_agent(agent_name)
                self._ensure_outside_trash(chat_key)
                sql = "SELECT 1 FROM messages WHERE project_dirname = ? AND chat_number = ? LIMIT 1"
                if conn.execute(sql, astuple(chat_key)).fetchone() is None:
                    raise InvalidOperationError("the chat has no messages yet")
                if command == SideChatCommand.WRAPUP:
                    marks = self.core.services.chat.list_marks(chat_key.project_dirname)
                    if marks.get(chat_key.chat_number) == ChatMark.WORKING:
                        raise InvalidOperationError("an agent writes in the chat: wait until it has finished, or stop it")
                sql = (
                    "INSERT INTO side_chats (project_dirname, chat_number, side_chat_number, command, agent_name, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)"
                )
                side_chat_number = self.core.services.chat.take_side_chat_number(chat_key)
                side_chat_key = SideChatKey(chat_key.project_dirname, chat_key.chat_number, side_chat_number)
                now = datetime.now(UTC).isoformat(timespec="seconds")
                conn.execute(sql, (*astuple(side_chat_key), command, agent_name, now))
                side_message_key = self._insert_message(conn, side_chat_key, username, agent_name, text)
            self._start_writing(side_message_key)
        return side_chat_key

    def send_message(self, side_chat_key: SideChatKey, username: str, text: str) -> None:
        """Add the message *text* of user *username* to the side chat, and have its agent answer it.

        The call returns at once: the answer is `writing` from now on, and the agent writes it in a thread, with the model
        and the effort set for it in the main chat. NotFoundError for a key no side chat has; InvalidOperationError for an
        empty text, a main chat in the trash, and while the agent writes the answer before.
        """
        if not text.strip():
            raise InvalidOperationError("the message is empty")
        with self._lock:
            with self.core.db.transaction() as conn:
                side_chat = self.get_side_chat(side_chat_key)
                self._ensure_outside_trash(side_chat_key.chat_key)
                self._ensure_not_writing(side_chat_key)
                side_message_key = self._insert_message(conn, side_chat_key, username, side_chat.agent_name, text)
            self._start_writing(side_message_key)

    def delete_side_chat(self, side_chat_key: SideChatKey) -> None:
        """Delete the side chat for good, with its messages and the record of its runs. The files its agent changed stay.

        NotFoundError for a key no side chat has; InvalidOperationError for a main chat in the trash, and while the agent
        writes there.
        """
        with self.core.db.transaction() as conn:
            self.get_side_chat(side_chat_key)
            self._ensure_outside_trash(side_chat_key.chat_key)
            self._ensure_not_writing(side_chat_key)
            self.core.services.agent.delete_side_chat_runs(side_chat_key)
            sql = "DELETE FROM side_messages WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ?"
            conn.execute(sql, astuple(side_chat_key))
            sql = "DELETE FROM side_chats WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ?"
            conn.execute(sql, astuple(side_chat_key))

    def list_side_chats(self, chat_key: ChatKey) -> list[SideChat]:
        """The side chats of chat *chat_key*, the one opened last first; NotFoundError for a key no chat has."""
        self.core.services.chat.get_chat(chat_key)
        sql = (
            f"{_SELECT} WHERE side_chats.project_dirname = ? AND side_chats.chat_number = ?"
            " ORDER BY side_chats.side_chat_number DESC"
        )
        return [SideChat.from_row(row) for row in self.core.db.conn.execute(sql, astuple(chat_key))]

    def get_side_chat(self, side_chat_key: SideChatKey) -> SideChat:
        """The side chat *side_chat_key* names; NotFoundError for a key no side chat has."""
        sql = f"{_SELECT} WHERE side_chats.project_dirname = ? AND side_chats.chat_number = ? AND side_chats.side_chat_number = ?"
        row = self.core.db.conn.execute(sql, astuple(side_chat_key)).fetchone()
        if row is None:
            raise NotFoundError(f"side chat {side_chat_key.side_chat_number} not found")
        return SideChat.from_row(row)

    def list_messages(self, side_chat_key: SideChatKey) -> list[SideMessage]:
        """The messages of the side chat, each with its answer, in order; NotFoundError for a key no side chat has."""
        self.get_side_chat(side_chat_key)
        sql = (
            "SELECT * FROM side_messages WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ?"
            " ORDER BY side_message_number"
        )
        return [SideMessage.from_row(row) for row in self.core.db.conn.execute(sql, astuple(side_chat_key))]

    def get_message(self, side_message_key: SideMessageKey) -> SideMessage:
        """The message *side_message_key* names, with its answer; NotFoundError for a key no message has."""
        sql = (
            "SELECT * FROM side_messages"
            " WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ? AND side_message_number = ?"
        )
        row = self.core.db.conn.execute(sql, astuple(side_message_key)).fetchone()
        if row is None:
            raise NotFoundError(f"message {side_message_key.side_message_number} not found")
        return SideMessage.from_row(row)

    def list_steps(self, side_message_key: SideMessageKey) -> list[AgentStep]:
        """What the agent has done so far to answer the message, in order; empty unless it writes that answer now.

        NotFoundError for a key no message has.
        """
        self.get_message(side_message_key)
        with self._lock:
            writing = self._writings.get(side_message_key)
            return [] if writing is None else list(writing.steps)

    def stop_answer(self, side_message_key: SideMessageKey) -> None:
        """Stop the agent that writes the answer to the message, and return at once.

        The answer is `writing` until the agent is gone, and then fails with the user's stop as the reason. Nothing happens
        to an answer that has ended. NotFoundError for a key no message has.
        """
        self.get_message(side_message_key)
        with self._lock:
            writing = self._writings.get(side_message_key)
            if writing is not None:
                writing.stop("stopped by the user")

    def _ensure_outside_trash(self, chat_key: ChatKey) -> None:
        """InvalidOperationError for a main chat in the trash: nobody writes in its side chats. NotFoundError for no chat."""
        if self.core.services.chat.get_chat(chat_key).in_trash:
            raise InvalidOperationError("the chat is in the trash: restore it first")

    def _ensure_not_writing(self, side_chat_key: SideChatKey) -> None:
        """InvalidOperationError while the agent of the side chat writes an answer there."""
        sql = (
            "SELECT agent_name FROM side_chats JOIN side_messages USING (project_dirname, chat_number, side_chat_number)"
            " WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ? AND finished_at IS NULL"
        )
        row = self.core.db.conn.execute(sql, astuple(side_chat_key)).fetchone()
        if row is not None:
            raise InvalidOperationError(f"{row['agent_name']} writes here now: wait until it has finished, or stop it")

    def _insert_message(
        self, conn: sqlite3.Connection, side_chat_key: SideChatKey, username: str, agent_name: str, text: str
    ) -> SideMessageKey:
        """Store a message of user *username* in the side chat, its answer still `writing`, and return its key.

        In the transaction of *conn*. The answer gets the model and the effort set for agent *agent_name* in the main chat
        now.
        """
        model, effort = self.core.services.agent.get_model_setting(agent_name, side_chat_key.chat_key).used()
        sql = (
            "SELECT coalesce(max(side_message_number), 0) + 1 FROM side_messages"
            " WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ?"
        )
        side_message_key = SideMessageKey(
            side_chat_key.project_dirname,
            side_chat_key.chat_number,
            side_chat_key.side_chat_number,
            int(conn.execute(sql, astuple(side_chat_key)).fetchone()[0]),
        )
        sql = (
            "INSERT INTO side_messages (project_dirname, chat_number, side_chat_number, side_message_number,"
            " username, text, model, effort, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        now = datetime.now(UTC).isoformat(timespec="seconds")
        conn.execute(sql, (*astuple(side_message_key), username, text, model, effort, now))
        return side_message_key

    def _start_writing(self, side_message_key: SideMessageKey) -> None:
        """Start the thread in which the agent answers the message. The lock is held."""
        name = "side-message-" + "-".join(map(str, astuple(side_message_key)))
        thread = threading.Thread(target=self._write, args=(side_message_key,), name=name)
        self._writings[side_message_key] = SideWriting(thread)
        thread.start()

    def _write(self, side_message_key: SideMessageKey) -> None:
        """The body of an agent's thread: have the agent answer the message, and store what it gave.

        The project folder is committed before the agent starts and when it has ended. A git error before the agent fails
        the answer, and the agent does not start: it must not change files while the history does not work.
        """
        with self._lock:
            writing = self._writings[side_message_key]
        try:
            try:
                # What changed outside any answer, such as a file the user edited by hand.
                self.core.services.git.commit(side_message_key.project_dirname, "Changes outside a chat")
                result = self._run_agent(side_message_key, writing)
            except Exception as e:  # any failure, not only the agent's: the answer must never stay `writing`
                failed = AgentRunResult(text=None, error=f"{type(e).__name__}: {e}", agent_session_id=None)
                self._finish(side_message_key, failed)
                raise
            with self._lock:
                reason = writing.stop_reason
            if result.error is not None and reason is not None:  # killed: its own error would only name the exit code
                result = replace(result, error=reason)
            self._finish(side_message_key, result)
        finally:
            with self._lock:
                del self._writings[side_message_key]

    def _run_agent(self, side_message_key: SideMessageKey, writing: SideWriting) -> AgentRunResult:
        """Run the agent of the side chat in the project folder on the message, in the session it has there."""
        side_chat = self.get_side_chat(side_message_key.side_chat_key)
        messages = self.list_messages(side_chat.key)  # the message is the last: no other comes while the agent writes
        cwd = self.core.projects_dir / side_chat.project_dirname
        tmp_dir = self.core.services.project.prepare_run(side_chat.key.chat_key)

        def spawned(kill: Kill, _send: Send) -> None:
            with self._lock:
                writing.kill = kill
                if writing.stop_reason is not None:  # the stop came before the agent started, and found nothing to kill
                    kill()

        def on_step(step: AgentStep) -> None:
            with self._lock:
                writing.add_step(step)

        def run(agent_session_id: str | None) -> AgentRunResult:
            return self.core.services.agent.run_agent(
                side_chat.agent_name,
                side_message_key,
                cwd,
                tmp_dir,
                build_prompt(side_chat, messages, resumed=agent_session_id is not None),
                agent_session_id,
                messages[-1].model,
                messages[-1].effort,
                None,  # no answer token: the agent asks no other agent, and does not title the main chat
                spawned,
                on_step,
            )

        if side_chat.agent_session_id is not None:
            result = run(side_chat.agent_session_id)
            if not result.agent_session_lost:
                return result
        return run(None)

    def _finish(self, side_message_key: SideMessageKey, result: AgentRunResult) -> None:
        """Commit what changed in the project folder, then make the answer final with *result*, and keep the agent's session.

        A git error does not change the answer: it is raised after the answer is stored, and the next commit takes the
        changes.
        """
        side_chat = self.get_side_chat(side_message_key.side_chat_key)
        try:
            chat = self.core.services.chat.get_chat(side_chat.key.chat_key)
            message = self.get_message(side_message_key)
            text = side_chat.shown_title if side_message_key.side_message_number == 1 else message.text
            subject = text.strip().splitlines()[0]
            if len(subject) > 72:
                subject = subject[:71] + "…"
            body = (
                f"Chat: {chat.shown_title} ({chat.chat_number})\n"
                f"Side chat: {side_chat.side_chat_number}, message {side_message_key.side_message_number}\n"
                f"Agent: {side_chat.agent_name}"
            )
            self.core.services.git.commit(side_chat.project_dirname, f"{subject}\n\n{body}")
        finally:
            # In `finally`: a git error must not leave the answer `writing`.
            with self.core.db.transaction() as conn:
                if result.agent_session_id is not None:  # a run that named none leaves the session the agent had
                    sql = (
                        "UPDATE side_chats SET agent_session_id = ?"
                        " WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ?"
                    )
                    conn.execute(sql, (result.agent_session_id, *astuple(side_chat.key)))
                sql = (
                    "UPDATE side_messages SET answer = ?, error = ?, finished_at = ?"
                    " WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ? AND side_message_number = ?"
                )
                now = datetime.now(UTC).isoformat(timespec="seconds")
                conn.execute(sql, (result.text, result.error, now, *astuple(side_message_key)))
