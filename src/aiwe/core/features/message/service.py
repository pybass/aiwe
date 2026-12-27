"""The messages of a chat: a message of the user to an agent, and the answers of agents to the user and to each other."""

import json
import secrets
import sqlite3
import threading
from dataclasses import asdict, astuple, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, override

from aiwe.core.db.models import (
    Answer,
    Chat,
    ChatKey,
    FileChange,
    Message,
    MessageKey,
    Proposal,
    ProposalKey,
    UserMessage,
    message_from_row,
)
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.agent.contract import AgentRunResult, AgentStep, Kill, Send
from aiwe.core.features.file.folder import make_aiwe_dir, uploads_dropped_on_error
from aiwe.core.features.file.upload import Upload
from aiwe.core.features.message.chat_text import chat_text
from aiwe.core.features.message.prompt import build_prompt, with_attachments
from aiwe.core.features.message.writing import AnswerWriting
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core

_STOPPED = "the app stopped before the answer was done"


class MessageService(Service):
    """Owner of the `messages` and `proposals` tables, and of the threads in which the agents write their answers.

    An agent writes outside any request: `send_message` and `ask` return at once, and the answer says how the writing
    goes.
    """

    def __init__(self, core: Core) -> None:
        super().__init__(core)
        self._lock = threading.Lock()  # guards the fields below
        # Every answer that is `writing`, by its key: one an agent writes now, and one that waits for its agent.
        self._writings: dict[MessageKey, AnswerWriting] = {}
        self._changed = threading.Condition(self._lock)  # told when a writing is gone or gets a stop reason

    @override
    def on_start(self) -> None:
        """Fail every answer a previous app left `writing`, then write the text file of every chat again.

        No agent writes such an answer, and it would show as writing forever. Every file is written again because a
        new version of the app may give the files another form.
        """
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self.core.db.transaction() as conn:
            # The kind is named: a message of the user has no `finished_at` either.
            sql = "UPDATE messages SET error = ?, finished_at = ? WHERE kind = 'answer' AND finished_at IS NULL"
            conn.execute(sql, (_STOPPED, now))
        for row in self.core.db.conn.execute("SELECT project_dirname, chat_number FROM chats").fetchall():
            self.write_chat_file(ChatKey(row["project_dirname"], row["chat_number"]))

    @override
    def on_stop(self) -> None:
        """Kill every agent that writes, then wait until its answer is stored: the database closes next."""
        with self._lock:
            writings = list(self._writings.values())
            for writing in writings:
                self._stop(writing, _STOPPED)
        for writing in writings:
            writing.thread.join()

    def send_message(self, chat_key: ChatKey, username: str, agent_name: str, text: str, upload: Upload | None) -> None:
        """Add the message of user *username* to the chat, with *text* as given, and have agent *agent_name* answer it.

        The message keeps its user: `list_author_usernames` gives the users an answer was written for. The call returns at
        once: the answer is `writing` from now on, and the agent writes it in a thread, with the model and the effort
        set for it in the chat. An agent that still writes an answer to the user in this chat starts no second one: the
        message goes into the run that goes on. When the agent takes no more into it, is being stopped, or answers
        another agent, the new answer waits until the agent is free, and later messages to the agent are added to it.
        *upload* is the files of the message, which came ahead of it; None = it has none. They go to the uploads of the
        project with the message, as `FileService.take_upload` moves them: a message that is refused leaves none there.
        The text file of the chat is written again at once, with the message in it and without the answer. A finished
        chat is open again.

        InvalidOperationError for a message the app refuses: an empty text, a chat in the trash, a file that did not
        arrive whole, or a bad file name.
        NotFoundError for a key no chat has, or a name no agent has.
        """
        self._get_chat_outside_trash(chat_key)
        self._send(chat_key.project_dirname, chat_key.chat_number, username, agent_name, text, upload, None, {})

    def create_chat_with_message(
        self,
        project_dirname: str,
        username: str,
        agent_name: str,
        text: str,
        upload: Upload | None,
        model_settings: dict[str, tuple[str, str | None]],
    ) -> ChatKey:
        """Add a chat to the project with the message of user *username* as its first, and return the key of the chat.

        Agent *agent_name* answers the message, which is sent as `send_message` sends one. *model_settings* is what
        agents write with in the chat, by agent name: the model and the effort, as `AgentService.set_model_setting`
        takes them. The chat, its settings and the message are stored in one transaction: a message that is refused
        leaves no chat.

        The errors of `send_message` and of `AgentService.set_model_setting`. NotFoundError also for a dirname no project
        has.
        """
        return self._send(project_dirname, None, username, agent_name, text, upload, None, model_settings)

    def create_project_chat_with_message(
        self,
        project_dirname: str,
        username: str,
        agent_name: str,
        text: str,
        upload: Upload | None,
        model_settings: dict[str, tuple[str, str | None]],
    ) -> None:
        """Store the project chat of the project with the message of user *username* as its first.

        As `create_chat_with_message`, for chat 0. When the chat is stored already, by a first message sent meanwhile,
        the message goes there, and *model_settings* become its settings all the same.
        """
        self._send(project_dirname, 0, username, agent_name, text, upload, None, model_settings)

    def send_proposal(self, proposal_key: ProposalKey, username: str, agent_name: str, text: str, upload: Upload | None) -> None:
        """Send *text* to agent *agent_name* as the message of user *username*, and delete proposal *proposal_key*.

        The message goes to the chat of the proposal as `send_message` sends one, and keeps no link to the proposal.
        It gets the files of the proposal that are still in the uploads, then those of *upload*. The message is stored and the
        proposal deleted in one transaction: a send that is refused leaves the proposal, and of two sends of one
        proposal one passes.

        The errors of `send_message`. NotFoundError also for a key no proposal has.
        """
        proposal = self.get_proposal(proposal_key)
        self._get_chat_outside_trash(proposal.chat_key)
        self._send(proposal.project_dirname, proposal.chat_number, username, agent_name, text, upload, proposal, {})

    def ask(self, answer_token: str, agent_name: str, text: str) -> Answer:
        """Have agent *agent_name* answer the question *text* of the agent that holds *answer_token*, and return that answer.

        The call returns at once, with the answer `writing`: the asked agent writes it in a thread, with the model and
        the effort set for it in the chat and no token of its own, so it asks no one. *answer_token* is what a run of an
        agent got to write an answer to the user; the new answer belongs to that answer.

        InvalidOperationError for a token no agent that may still ask holds, an empty text, the asking agent itself,
        or an agent that writes in the chat now or has an answer that waits there. NotFoundError for a name no agent has.
        """
        if not text.strip():
            raise InvalidOperationError("the question is empty")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._lock:
            asking = self._asking_answer(answer_token)
            self.core.services.agent.get_agent(agent_name)
            if agent_name == asking.agent_name:
                raise InvalidOperationError("you cannot ask yourself")
            with self.core.db.transaction() as conn:
                # One agent has one session of its CLI in a chat, and two runs would resume it at once.
                sql = (
                    "SELECT 1 FROM messages"
                    " WHERE project_dirname = ? AND chat_number = ? AND agent_name = ? AND finished_at IS NULL"
                )
                if conn.execute(sql, (*astuple(asking.chat_key), agent_name)).fetchone() is not None:
                    raise InvalidOperationError(f"{agent_name} writes in this chat now: ask it again when it has finished")
                model, effort = self.core.services.agent.get_model_setting(agent_name, asking.chat_key).used()
                message_key = self._next_message_key(conn, asking.chat_key)
                sql = (
                    "INSERT INTO messages (project_dirname, chat_number, message_number, kind,"
                    " asked_by_message_number, question, agent_name, model, effort, created_at)"
                    " VALUES (?, ?, ?, 'answer', ?, ?, ?, ?, ?, ?)"
                )
                conn.execute(sql, (*astuple(message_key), asking.message_number, text, agent_name, model, effort, now))
            self._start_writing(message_key, agent_name, asking.key)
        return self._get_asked_answer(asking.key, message_key.message_number)

    def get_asking_answer(self, answer_token: str) -> Answer:
        """The answer to the user that the agent that holds *answer_token* writes now.

        InvalidOperationError for a token no agent that may still act holds: the token is wrong, the agent is gone, or
        it is being stopped.
        """
        with self._lock:
            return self._asking_answer(answer_token)

    def list_author_usernames(self, message_key: MessageKey) -> list[str | None]:
        """The users who wrote the messages that answer *message_key* answers: the one it replies to, then those added to it.

        None stands for a user deleted since. Empty for a message that is not an answer to the user.
        """
        sql = (
            "SELECT request.username FROM messages JOIN messages AS request"
            " ON (request.project_dirname, request.chat_number) = (messages.project_dirname, messages.chat_number)"
            " AND (request.message_number = messages.reply_to_message_number"
            " OR request.added_to_message_number = messages.message_number)"
            " WHERE messages.project_dirname = ? AND messages.chat_number = ? AND messages.message_number = ?"
            " ORDER BY request.message_number"
        )
        return [row["username"] for row in self.core.db.conn.execute(sql, astuple(message_key))]

    def get_asked_answer(self, answer_token: str, message_number: int) -> Answer:
        """Answer *message_number* to a question of the agent that holds *answer_token*, to follow it after `ask`.

        The number is one of the chat that agent writes in. InvalidOperationError for a token no agent that may still
        ask holds. NotFoundError for a number that is not of an answer to a question of that agent.
        """
        with self._lock:
            asking = self._asking_answer(answer_token)
        return self._get_asked_answer(asking.key, message_number)

    def stop_asked_answer(self, answer_token: str, message_number: int) -> None:
        """Stop the agent that writes answer *message_number* to a question of the agent that holds *answer_token*.

        For an asking agent that no longer waits for the answer. The call returns at once; the answer then fails with
        that as the reason. Nothing happens to an answer that is final. InvalidOperationError for a token no agent
        that may still ask holds. NotFoundError for a number that is not of an answer to a question of that agent.
        """
        answer = self.get_asked_answer(answer_token, message_number)
        with self._lock:
            writing = self._writings.get(answer.key)
            if writing is not None:
                self._stop(writing, "the agent that asked stopped waiting for the answer")

    def title_chat(self, answer_token: str, title: str) -> None:
        """Give the chat of the agent that holds *answer_token* its first title, *title*.

        *answer_token* is what a run of an agent got to write an answer to the user. InvalidOperationError for a token no
        agent that may still act holds, an empty title, or a chat that has a title: an agent titles a chat once.
        """
        with self._lock:
            chat_key = self._asking_answer(answer_token).chat_key
        self.core.services.chat.title_chat(chat_key, title)

    def list_messages(self, chat_key: ChatKey) -> list[UserMessage | Answer]:
        """The messages of the user in the chat and the answers to them, in the order of the chat.

        The answers of the agents to each other are left out: `list_talk` gives them. NotFoundError for a key no chat
        has.
        """
        self.core.services.chat.get_chat(chat_key)
        sql = (
            "SELECT * FROM messages WHERE project_dirname = ? AND chat_number = ? AND asked_by_message_number IS NULL"
            " ORDER BY message_number"
        )
        return [message_from_row(row) for row in self.core.db.conn.execute(sql, astuple(chat_key))]

    def list_talk(self, message_key: MessageKey) -> list[Answer]:
        """The answers to what the agent of answer *message_key* asked while it wrote that answer, each with its question.

        In the order they were asked. Empty for an answer whose agent asked no one, and for any other message.
        NotFoundError for a key no message has.
        """
        self.get_message(message_key)
        sql = (
            "SELECT * FROM messages WHERE project_dirname = ? AND chat_number = ? AND asked_by_message_number = ?"
            " ORDER BY message_number"
        )
        return [Answer.from_row(row) for row in self.core.db.conn.execute(sql, astuple(message_key))]

    def get_message(self, message_key: MessageKey) -> Message:
        """The message *message_key* names, as the class of its kind; NotFoundError for a key no message has."""
        sql = "SELECT * FROM messages WHERE project_dirname = ? AND chat_number = ? AND message_number = ?"
        row = self.core.db.conn.execute(sql, astuple(message_key)).fetchone()
        if row is None:
            raise NotFoundError(f"message {message_key.message_number} not found")
        return message_from_row(row)

    def list_steps(self, message_key: MessageKey) -> list[AgentStep]:
        """What the agent has done so far to write answer *message_key*, in order; empty unless an agent writes it now.

        NotFoundError for a key no message has.
        """
        self.get_message(message_key)
        with self._lock:
            writing = self._writings.get(message_key)
            return [] if writing is None else list(writing.steps)

    def get_wait_reason(self, message_key: MessageKey) -> str | None:
        """What the agent of answer *message_key* does now, while the answer waits for it; None when it does not wait.

        NotFoundError for a key no message has.
        """
        self.get_message(message_key)
        with self._lock:
            earlier = self._earlier_writing(message_key) if message_key in self._writings else None
            if earlier is None:
                return None
            if earlier.stop_reason is not None:
                return f"{earlier.agent_name} is being stopped"
            if earlier.asking_answer_key is not None:
                return f"{earlier.agent_name} answers {self._writings[earlier.asking_answer_key].agent_name} now"
            return f"{earlier.agent_name} ends its last answer"

    def stop_answer(self, message_key: MessageKey) -> None:
        """Stop the agent that writes answer *message_key* and the agents it asked, and return at once.

        Each answer is `writing` until its agent is gone. It then fails with the user's stop as the reason. An answer
        that waits for its agent fails at once, and what the agent does now goes on. Nothing happens to a message that
        is not `writing`. NotFoundError for a key no message has.
        """
        self.get_message(message_key)
        with self._lock:
            for written_key, writing in self._writings.items():
                if message_key in (written_key, writing.asking_answer_key):
                    self._stop(writing, "stopped by the user")

    def list_proposals(self, chat_key: ChatKey) -> list[Proposal]:
        """The proposals that wait in the chat, the oldest first; NotFoundError for a key no chat has."""
        self.core.services.chat.get_chat(chat_key)
        sql = "SELECT * FROM proposals WHERE project_dirname = ? AND chat_number = ? ORDER BY proposal_number"
        return [Proposal.from_row(row) for row in self.core.db.conn.execute(sql, astuple(chat_key))]

    def get_proposal(self, proposal_key: ProposalKey) -> Proposal:
        """The proposal *proposal_key* names; NotFoundError for a key no proposal has, such as one that was sent or deleted."""
        sql = "SELECT * FROM proposals WHERE project_dirname = ? AND chat_number = ? AND proposal_number = ?"
        row = self.core.db.conn.execute(sql, astuple(proposal_key)).fetchone()
        if row is None:
            raise NotFoundError(f"proposal {proposal_key.proposal_number} not found")
        return Proposal.from_row(row)

    def create_proposal(self, chat_key: ChatKey, username: str, text: str, upload: Upload | None) -> None:
        """Add a proposal of user *username* to the chat, with *text* as given: a message for another user to send.

        No agent gets it, and the text file of the chat does not hold it. A finished chat is open again. The files of
        *upload* go to the uploads of the project at once, as `send_message` moves the files of a message.

        InvalidOperationError for an empty text, a chat in the trash, the project chat, a file that did not arrive whole,
        or a bad file name. NotFoundError for a key no chat has.
        """
        if not text.strip():
            raise InvalidOperationError("the proposal is empty")
        if chat_key.is_project_chat:
            raise InvalidOperationError("nobody writes a proposal in the project chat")
        self._get_chat_outside_trash(chat_key)
        attachments = self.core.services.file.take_upload(username, chat_key.project_dirname, upload)
        root = self.core.projects_dir / chat_key.project_dirname
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with uploads_dropped_on_error(root, attachments), self.core.db.transaction() as conn:
            self._insert_proposal(conn, chat_key, username, text, json.dumps(attachments, ensure_ascii=False), now)

    def create_chat_with_proposal(self, project_dirname: str, username: str, text: str, upload: Upload | None) -> ChatKey:
        """Add a chat to the project with a proposal of user *username* as the first thing written there, and return its key.

        The proposal is as `create_proposal` writes one. The chat and the proposal are stored in one transaction: a
        proposal that is refused leaves no chat.

        InvalidOperationError for an empty text, a file that did not arrive whole, or a bad file name. NotFoundError for a
        dirname no project has.
        """
        if not text.strip():
            raise InvalidOperationError("the proposal is empty")
        self.core.services.project.get_project(project_dirname)
        attachments = self.core.services.file.take_upload(username, project_dirname, upload)
        root = self.core.projects_dir / project_dirname
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with uploads_dropped_on_error(root, attachments), self.core.db.transaction() as conn:
            chat_key = self.core.services.chat.create_chat(project_dirname)
            self._insert_proposal(conn, chat_key, username, text, json.dumps(attachments, ensure_ascii=False), now)
        return chat_key

    def update_proposal(self, proposal_key: ProposalKey, text: str) -> None:
        """Give the proposal the text *text*, as given. Its files stay, and so does the time it was written.

        InvalidOperationError for an empty text or a chat in the trash. NotFoundError for a key no proposal has, such
        as one sent a moment ago.
        """
        if not text.strip():
            raise InvalidOperationError("the proposal is empty")
        with self.core.db.transaction() as conn:
            sql = (
                "UPDATE proposals SET text = ? WHERE project_dirname = ? AND chat_number = ? AND proposal_number = ?"
                " AND NOT (SELECT in_trash FROM chats"
                " WHERE chats.project_dirname = proposals.project_dirname AND chats.chat_number = proposals.chat_number)"
            )
            if conn.execute(sql, (text, *astuple(proposal_key))).rowcount == 0:
                self.get_proposal(proposal_key)
                raise InvalidOperationError("the chat is in the trash: restore it first")

    def delete_proposal(self, proposal_key: ProposalKey) -> None:
        """Delete the proposal; its files stay in the uploads.

        NotFoundError for a key no proposal has; InvalidOperationError for a proposal of a chat in the trash.
        """
        with self.core.db.transaction() as conn:
            self._delete_proposal(conn, proposal_key)

    def _insert_proposal(
        self, conn: sqlite3.Connection, chat_key: ChatKey, username: str, text: str, attachments: str, now: str
    ) -> None:
        """Store a proposal of user *username* in the chat, in the transaction of *conn*, under the next number of the chat.

        *attachments* is the JSON the row keeps. InvalidOperationError for a chat in the trash: the chat may have gone
        there while the files were moved.
        """
        proposal_number = self.core.services.chat.take_proposal_number(chat_key)
        sql = (
            "INSERT INTO proposals (project_dirname, chat_number, proposal_number, username, text, attachments, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        conn.execute(sql, (*astuple(chat_key), proposal_number, username, text, attachments, now))

    def _get_chat_outside_trash(self, chat_key: ChatKey) -> Chat:
        """The chat *chat_key* names, for a message or a proposal that is written there.

        NotFoundError for a key no chat has; InvalidOperationError for a chat in the trash, where nobody writes.
        """
        chat = self.core.services.chat.get_chat(chat_key)
        if chat.in_trash:
            raise InvalidOperationError("the chat is in the trash: restore it first")
        return chat

    def _send(
        self,
        project_dirname: str,
        chat_number: int | None,
        username: str,
        agent_name: str,
        text: str,
        upload: Upload | None,
        proposal: Proposal | None,
        model_settings: dict[str, tuple[str, str | None]],
    ) -> ChatKey:
        """Store the message of user *username* in chat *chat_number* of project *project_dirname*; agent *agent_name* answers it.

        The work of `send_message`; gives the key of the chat. None for *chat_number* = the message starts a chat: the
        transaction that stores the message first makes the chat. 0 = the transaction first stores the project chat,
        unless it is there. *model_settings* become settings of the chat in that transaction. With
        *proposal*, a proposal of the chat, the message also gets its files, and the proposal is deleted in that
        transaction.
        """
        if not text.strip():
            raise InvalidOperationError("the message is empty")
        root = self.core.projects_dir / project_dirname
        self.core.services.agent.get_agent(agent_name)
        # Not under the lock: where the files must be copied, a large one takes long.
        uploaded = self.core.services.file.take_upload(username, project_dirname, upload)
        attachments = uploaded
        if proposal is not None:
            # Without a file deleted from the uploads since: the agent would look for it.
            attachments = [path for path in proposal.attachments if (root / path).is_file()] + uploaded
        stored_attachments = json.dumps(attachments, ensure_ascii=False)
        agent_text = with_attachments(text, attachments)
        # Held from the check to the start of the thread: an answer that is `writing` in the database is in `_writings`.
        with self._lock:
            with uploads_dropped_on_error(root, uploaded), self.core.db.transaction() as conn:
                # Both services write in this transaction: a refusal below undoes the chat too.
                if chat_number is None:
                    chat_key = self.core.services.chat.create_chat(project_dirname)
                elif chat_number == 0:
                    chat_key = self.core.services.chat.create_project_chat(project_dirname)
                else:
                    chat_key = ChatKey(project_dirname, chat_number)
                    self.core.services.chat.reopen_chat(chat_key)
                for setting_agent_name, setting in model_settings.items():
                    self.core.services.agent.set_model_setting(setting_agent_name, chat_key, *setting)
                if proposal is not None:
                    # First: a refusal below undoes it, so the proposal goes only when its message is stored.
                    self._delete_proposal(conn, proposal.key)
                # The latest: when the agent has more than one, that is the one that waits for the others.
                sql = (
                    "SELECT message_number FROM messages"
                    " WHERE project_dirname = ? AND chat_number = ? AND agent_name = ? AND finished_at IS NULL"
                    " ORDER BY message_number DESC LIMIT 1"
                )
                row = conn.execute(sql, (*astuple(chat_key), agent_name)).fetchone()
                writing = None
                if row is not None:
                    writing = self._writings[MessageKey(project_dirname, chat_key.chat_number, row["message_number"])]
                joins = writing is not None and writing.takes_messages()
                user_message_key = self._next_message_key(conn, chat_key)
                sql = (
                    "INSERT INTO messages (project_dirname, chat_number, message_number, kind,"
                    " username, added_to_message_number, text, attachments, created_at)"
                    " VALUES (?, ?, ?, 'user', ?, ?, ?, ?, ?)"
                )
                added_to = row["message_number"] if joins else None
                # Inside the transaction: `_prompt` counts a message with an earlier time than a run as one that run could read.
                now = datetime.now(UTC).isoformat(timespec="seconds")
                conn.execute(sql, (*astuple(user_message_key), username, added_to, text, stored_attachments, now))
                answer_key = None if joins else self._insert_answer(conn, user_message_key, agent_name)
            # After the commit: an agent never gets a message the chat does not hold.
            if writing is not None and joins and not writing.add(agent_text):
                with self.core.db.transaction() as conn:
                    sql = (
                        "UPDATE messages SET added_to_message_number = NULL"
                        " WHERE project_dirname = ? AND chat_number = ? AND message_number = ?"
                    )
                    conn.execute(sql, astuple(user_message_key))
                    answer_key = self._insert_answer(conn, user_message_key, agent_name)
            if answer_key is not None:
                self._start_writing(answer_key, agent_name, None)
        # With the message in it, before any answer: a link to the message leads an agent of another chat to this file.
        self.write_chat_file(chat_key)
        return chat_key

    def _insert_answer(self, conn: sqlite3.Connection, user_message_key: MessageKey, agent_name: str) -> MessageKey:
        """Store the answer of agent *agent_name* to message *user_message_key*, still `writing`, and return its key.

        In the transaction of *conn*. The answer gets the model and the effort set for the agent in the chat now.
        """
        chat_key = user_message_key.chat_key
        model, effort = self.core.services.agent.get_model_setting(agent_name, chat_key).used()
        answer_key = self._next_message_key(conn, chat_key)
        sql = (
            "INSERT INTO messages (project_dirname, chat_number, message_number, kind,"
            " reply_to_message_number, agent_name, model, effort, created_at)"
            " VALUES (?, ?, ?, 'answer', ?, ?, ?, ?, ?)"
        )
        now = datetime.now(UTC).isoformat(timespec="seconds")
        conn.execute(sql, (*astuple(answer_key), user_message_key.message_number, agent_name, model, effort, now))
        return answer_key

    def _delete_proposal(self, conn: sqlite3.Connection, proposal_key: ProposalKey) -> None:
        """Delete the proposal in the transaction of *conn*, unless its chat is in the trash.

        NotFoundError for a key no proposal has, such as one sent a moment ago; InvalidOperationError for a proposal
        of a chat in the trash.
        """
        sql = (
            "DELETE FROM proposals WHERE project_dirname = ? AND chat_number = ? AND proposal_number = ?"
            " AND NOT (SELECT in_trash FROM chats"
            " WHERE chats.project_dirname = proposals.project_dirname AND chats.chat_number = proposals.chat_number)"
        )
        if conn.execute(sql, astuple(proposal_key)).rowcount == 0:
            self.get_proposal(proposal_key)  # NotFoundError for a key no proposal has
            raise InvalidOperationError("the chat is in the trash: restore it first")

    @staticmethod
    def _next_message_key(conn: sqlite3.Connection, chat_key: ChatKey) -> MessageKey:
        """The key for a new message of the chat: the largest number there plus one.

        For the transaction of *conn* that stores the message: no other message gets the number meanwhile.
        """
        sql = "SELECT coalesce(max(message_number), 0) + 1 FROM messages WHERE project_dirname = ? AND chat_number = ?"
        return MessageKey(chat_key.project_dirname, chat_key.chat_number, int(conn.execute(sql, astuple(chat_key)).fetchone()[0]))

    def _stop(self, writing: AnswerWriting, reason: str) -> None:
        """Stop the agent of *writing* for *reason*, or its wait; a reason it already has stays. The lock is held."""
        if writing.stop_reason is None:
            writing.stop_reason = reason
            self._changed.notify_all()
        if writing.kill is not None:
            writing.kill()

    def _asking_answer(self, answer_token: str) -> Answer:
        """The answer whose agent holds *answer_token* and may still act on the app: ask an agent, or title the chat.

        The lock is held. InvalidOperationError when there is none: the token is wrong, the agent is gone, or it is being stopped.
        """
        for message_key, writing in self._writings.items():
            token = writing.answer_token
            held = token is not None and secrets.compare_digest(token.encode(), answer_token.encode())
            if held and writing.stop_reason is None:
                sql = "SELECT * FROM messages WHERE project_dirname = ? AND chat_number = ? AND message_number = ?"
                return Answer.from_row(self.core.db.conn.execute(sql, astuple(message_key)).fetchone())
        raise InvalidOperationError("only the agent the user wrote to can do this, and only while it writes its answer")

    def _get_asked_answer(self, asking_answer_key: MessageKey, message_number: int) -> Answer:
        """Answer *message_number*, of the same chat, to a question asked for answer *asking_answer_key*.

        NotFoundError when it is not one.
        """
        sql = (
            "SELECT * FROM messages WHERE project_dirname = ? AND chat_number = ? AND asked_by_message_number = ?"
            " AND message_number = ?"
        )
        row = self.core.db.conn.execute(sql, (*astuple(asking_answer_key), message_number)).fetchone()
        if row is None:
            raise NotFoundError(f"answer {message_number} not found")
        return Answer.from_row(row)

    def _start_writing(self, message_key: MessageKey, agent_name: str, asking_answer_key: MessageKey | None) -> None:
        """Start the thread in which agent *agent_name* writes answer *message_key*. The lock is held.

        *asking_answer_key* is the answer the question was asked for; None = an answer to the user, whose agent gets a
        token to ask and to title the chat with.
        """
        name = f"message-{message_key.project_dirname}-{message_key.chat_number}-{message_key.message_number}"
        thread = threading.Thread(target=self._write, args=(message_key, agent_name), name=name)
        answer_token = secrets.token_urlsafe() if asking_answer_key is None else None
        self._writings[message_key] = AnswerWriting(thread, agent_name, asking_answer_key, answer_token)
        thread.start()

    def _write(self, message_key: MessageKey, agent_name: str) -> None:
        """The body of an agent's thread: have agent *agent_name* write answer *message_key*, and store what it gave.

        An agent that still writes an earlier answer in the chat ends it first. An answer stopped by then fails with
        nothing run or committed. When the agent starts, the answer gets that time as its `created_at`: `_prompt` tells
        by it what the agent has seen.

        Around an answer to the user the project folder is committed: before the agent starts and when it has ended. A
        git error before the agent fails the answer like any other failure here, so the agent does not start. An
        answer to a question is inside the two commits of the answer it was asked for.
        """
        with self._lock:
            writing = self._writings[message_key]
        to_user = writing.asking_answer_key is None
        try:
            if not self._wait_for_earlier(message_key):
                never_ran = AgentRunResult(text=None, error=writing.stop_reason, agent_session_id=None)
                self._store_result(message_key, never_ran, [], to_user)
                return
            try:
                with self.core.db.transaction() as conn:
                    sql = (
                        "UPDATE messages SET created_at = ? WHERE project_dirname = ? AND chat_number = ? AND message_number = ?"
                    )
                    conn.execute(sql, (datetime.now(UTC).isoformat(timespec="seconds"), *astuple(message_key)))
                if to_user:
                    # What changed outside any answer, such as a file the user edited by hand.
                    self.core.services.git.commit(message_key.project_dirname, "Changes outside a chat")
                result = self._run_agent(message_key, agent_name)
            except Exception as e:  # any failure, not only the agent's: the answer must never stay `writing`
                failed = AgentRunResult(text=None, error=f"{type(e).__name__}: {e}", agent_session_id=None)
                self._finish(message_key, agent_name, failed, to_user)
                raise
            with self._lock:
                reason = writing.stop_reason
            if result.error is not None and reason is not None:  # killed: its own error would only name the exit code
                result = replace(result, error=reason)
            self._finish(message_key, agent_name, result, to_user)
        finally:
            with self._lock:
                del self._writings[message_key]
                self._changed.notify_all()

    def _wait_for_earlier(self, message_key: MessageKey) -> bool:
        """Wait until every earlier answer of the agent in the chat is stored; False when this one was stopped by then.

        An agent has one session of its CLI in a chat, and two runs would resume it at once. The next run reads the
        session from the stored answer, so the end of the CLI is too early.
        """
        with self._lock:
            writing = self._writings[message_key]
            self._changed.wait_for(lambda: writing.stop_reason is not None or self._earlier_writing(message_key) is None)
            return writing.stop_reason is None

    def _earlier_writing(self, message_key: MessageKey) -> AnswerWriting | None:
        """The first of the earlier answers that the agent of answer *message_key* still writes in the chat. The lock is held.

        None when the agent is free to write *message_key*.
        """
        agent_name = self._writings[message_key].agent_name
        # The answers of a chat stand in `_writings` in the order of their numbers: both are given under the lock.
        for key, writing in self._writings.items():
            earlier = key.chat_key == message_key.chat_key and key.message_number < message_key.message_number
            if earlier and writing.agent_name == agent_name:
                return writing
        return None

    def _run_agent(self, message_key: MessageKey, agent_name: str) -> AgentRunResult:
        """Run the agent in the project folder on what it has not seen of the chat, in the session it has there.

        The folder first gets the current `AGENTS.md` and the folders of `.aiwe` an agent writes to.
        """
        conn = self.core.db.conn
        chat_key = message_key.chat_key
        cwd = self.core.projects_dir / chat_key.project_dirname
        # Before every run: the rules of the server in it may have changed since the last one.
        self.core.services.project.write_agents_md(chat_key.project_dirname)
        aiwe_dir = make_aiwe_dir(cwd)
        # One folder for all the agents of the chat, so an asked agent finds what the asking one left there.
        tmp_dir = aiwe_dir / "scratch" / str(chat_key.chat_number)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        (aiwe_dir / "drafts").mkdir(exist_ok=True)  # the rules for agents name it as a folder that is there
        # The agent's latest answer with a session, to the user or to a question: that run saw the chat up to there.
        # A failed run that named no session is passed over, so the agent keeps the session it had before.
        sql = (
            "SELECT message_number, agent_session_id, created_at, error FROM messages"
            " WHERE project_dirname = ? AND chat_number = ? AND agent_name = ? AND agent_session_id IS NOT NULL"
            " ORDER BY message_number DESC LIMIT 1"
        )
        seen = conn.execute(sql, (*astuple(chat_key), agent_name)).fetchone()

        def spawned(kill: Kill, send: Send) -> None:
            with self._lock:
                writing = self._writings[message_key]
                writing.kill = kill
                writing.send = send
                # No run got them yet: they came before the agent started, or to a CLI that had lost its session and
                # ran nothing.
                for text in writing.added:
                    send(text)
                # The stop came before the agent started, and found nothing to kill.
                if writing.stop_reason is not None:
                    kill()

        def on_step(step: AgentStep) -> None:
            with self._lock:
                steps = self._writings[message_key].steps
                if steps and not steps[-1].done:  # the agent was still on it: this step is what came of it, or what is next
                    steps.pop()
                steps.append(step)

        sql = "SELECT model, effort FROM messages WHERE project_dirname = ? AND chat_number = ? AND message_number = ?"
        picked = conn.execute(sql, astuple(message_key)).fetchone()
        model, effort = picked["model"], picked["effort"]
        with self._lock:
            token = self._writings[message_key].answer_token
        run_agent = self.core.services.agent.run_agent
        if seen is not None:
            prompt = self._prompt(message_key, seen["message_number"], seen["created_at"], seen["error"])
            resumed = seen["agent_session_id"]
            result = run_agent(agent_name, message_key, cwd, tmp_dir, prompt, resumed, model, effort, token, spawned, on_step)
            if not result.agent_session_lost:
                return result
        # A new session, or the CLI lost the old one before anything ran: the agent gets the whole chat.
        prompt = self._prompt(message_key, None, None, None)
        return run_agent(agent_name, message_key, cwd, tmp_dir, prompt, None, model, effort, token, spawned, on_step)

    def _prompt(self, message_key: MessageKey, seen_number: int | None, seen_at: str | None, seen_error: str | None) -> str:
        """What the agent gets to write answer *message_key*: the message or the question it answers, after what it has not seen.

        *seen_number* is the number of the agent's answer whose run saw the chat up to it, *seen_at* its `created_at`;
        None = the agent saw nothing of the chat. *seen_error* is why that answer failed, such as the user's stop;
        None = it is done.
        """
        conn = self.core.db.conn
        # The answer answers a message of the user, `request`, or a question, which it holds itself. `asking` is the
        # agent that asked the question: the agent of the answer the question was asked for.
        sql = (
            "SELECT messages.created_at AS started_at, messages.agent_name,"
            " request.message_number, coalesce(request.text, messages.question) AS text,"
            " coalesce(request.attachments, '[]') AS attachments, asked_by.agent_name AS asking FROM messages"
            " LEFT JOIN messages AS request ON (request.project_dirname, request.chat_number, request.message_number)"
            " = (messages.project_dirname, messages.chat_number, messages.reply_to_message_number)"
            " LEFT JOIN messages AS asked_by ON (asked_by.project_dirname, asked_by.chat_number, asked_by.message_number)"
            " = (messages.project_dirname, messages.chat_number, messages.asked_by_message_number)"
            " WHERE messages.project_dirname = ? AND messages.chat_number = ? AND messages.message_number = ?"
        )
        request = conn.execute(sql, astuple(message_key)).fetchone()
        # Not seen: all but what was in the chat when the run of `seen_number` began, at `seen_at`. An answer was there
        # once it had ended. A number does not tell it alone: what came while an answer waited has a larger number, and
        # its run got it too. Times are to the second, and what came in the very second a run began counts as not seen:
        # an answer may come twice, never get lost. The agent's own answers are in its session. Only the messages of the
        # user and the answers to them: no agent is given the questions of another agent. `IS NOT` in place of `!=`: a
        # NULL there would drop every row.
        # What the user added to this answer is left out: the agent gets it once its CLI runs. What the user added to
        # the answer `seen_number` is seen when that run got to the end. A run that failed may not have read it, so it
        # comes again: twice at worst, never lost.
        sql = (
            "SELECT text, attachments, agent_name FROM messages"
            " WHERE project_dirname = :project_dirname AND chat_number = :chat_number"
            " AND (message_number < :message_number OR created_at < :started_at)"
            " AND message_number IS NOT :request_number AND message_number IS NOT :seen_number"
            " AND added_to_message_number IS NOT :message_number AND text IS NOT NULL AND asked_by_message_number IS NULL"
            " AND CASE WHEN :seen_number IS NULL THEN 1"
            " WHEN added_to_message_number = :seen_number THEN :seen_error IS NOT NULL"
            " ELSE NOT ((message_number < :seen_number OR created_at < :seen_at)"
            " AND (finished_at IS NULL OR finished_at < :seen_at OR agent_name = :agent_name)) END"
            " ORDER BY message_number"
        )
        values = {
            **asdict(message_key),
            "started_at": request["started_at"],
            "agent_name": request["agent_name"],
            "request_number": request["message_number"],
            "seen_number": seen_number,
            "seen_at": seen_at,
            "seen_error": seen_error,
        }
        rows = conn.execute(sql, values).fetchall()
        missed = [(row["agent_name"], with_attachments(row["text"], json.loads(row["attachments"]))) for row in rows]
        new_text = with_attachments(request["text"], json.loads(request["attachments"]))
        # Only the agent that answers the user titles the chat: an asked one has no token for it. The project chat has
        # no title.
        chat_key = message_key.chat_key
        untitled = (
            request["asking"] is None and not chat_key.is_project_chat and not self.core.services.chat.get_chat(chat_key).title
        )
        return build_prompt(missed, new_text, seen_error, request["asking"], untitled)

    def _finish(self, message_key: MessageKey, agent_name: str, result: AgentRunResult, to_user: bool) -> None:
        """Make answer *message_key* final with *result*: `done` with the text, or `failed` with the error and the text it has.

        An answer to the user first ends the agents it asked, then commits what changed in the project folder while it
        was written, and keeps the files of that commit. A git error does not change the answer: it is raised after the
        answer is stored with no files, and the next commit takes the changes.
        """
        chat_key = message_key.chat_key
        changed_files: list[FileChange] = []
        try:
            if to_user:
                # Before the commit, which must hold all they changed. No question comes after: the token is gone.
                with self._lock:
                    self._writings[message_key].answer_token = None
                    asked = [writing for writing in self._writings.values() if writing.asking_answer_key == message_key]
                    for writing in asked:
                        self._stop(writing, "the agent that asked ended its answer first")
                for writing in asked:
                    writing.thread.join()
                chat = self.core.services.chat.get_chat(chat_key)
                # The subject is from the user's message that started the answer: an agent finds a version by what
                # the user asked.
                sql = (
                    "SELECT request.text FROM messages JOIN messages AS request"
                    " ON (request.project_dirname, request.chat_number, request.message_number)"
                    " = (messages.project_dirname, messages.chat_number, messages.reply_to_message_number)"
                    " WHERE messages.project_dirname = ? AND messages.chat_number = ? AND messages.message_number = ?"
                )
                subject = self.core.db.conn.execute(sql, astuple(message_key)).fetchone()["text"].strip().splitlines()[0]
                if len(subject) > 72:
                    subject = subject[:71] + "…"
                body = (
                    f"Chat: {chat.shown_title} ({chat_key.chat_number})\nAgent: {agent_name}\n"
                    f"Message: {message_key.message_number}"
                )
                changed_files = self.core.services.git.commit(chat_key.project_dirname, f"{subject}\n\n{body}")
        finally:
            # In `finally`: a git error must not leave the answer `writing`.
            self._store_result(message_key, result, changed_files, to_user)

    def _store_result(
        self, message_key: MessageKey, result: AgentRunResult, changed_files: list[FileChange], to_user: bool
    ) -> None:
        """Store *result* as the end of answer *message_key*, with the files that changed while it was written.

        The chat of an answer to the user is unread from then on. The text file of the chat is written last, with the
        answer in it.
        """
        stored_files = json.dumps([asdict(change) for change in changed_files], ensure_ascii=False)
        if to_user:
            # Before the answer is stored: a page that then shows it as ended marks the chat read again.
            self.core.services.chat.mark_unread(message_key.chat_key)
        with self.core.db.transaction() as conn:
            sql = (
                "UPDATE messages SET text = ?, error = ?, agent_session_id = ?, finished_at = ?, changed_files = ?"
                " WHERE project_dirname = ? AND chat_number = ? AND message_number = ?"
            )
            # Inside the transaction: `_prompt` counts an answer that ended before a run began as one that run could read.
            now = datetime.now(UTC).isoformat(timespec="seconds")
            values = (result.text, result.error, result.agent_session_id, now, stored_files, *astuple(message_key))
            conn.execute(sql, values)
        self.write_chat_file(message_key.chat_key)

    def write_chat_file(self, chat_key: ChatKey) -> None:
        """Write the chat as text to `.aiwe/chats/<chat_number>.txt` of its project, over the file that is there.

        The file is a copy, for agents to search and for a folder that is copied away from the app. It is made from
        the database each time and never read back. The file of a chat in the trash goes to `.aiwe/trash/chats/`
        instead, which the search of an agent skips. The file the chat has in the other of the two folders is
        deleted. A project whose folder is gone gets no file. NotFoundError for a key no chat has.
        """
        # A transaction though it only reads: one thread at a time reads the chat and writes the file. Of two answers
        # that end at once, the file of the later read then stays. The chat is read inside it too, so the file lands
        # where the chat is by then, in the trash or out of it.
        with self.core.db.transaction() as conn:
            chat = self.core.services.chat.get_chat(chat_key)
            root = self.core.projects_dir / chat_key.project_dirname
            if not root.is_dir():
                return
            aiwe_dir = make_aiwe_dir(root)
            chats, trash = aiwe_dir / "chats", aiwe_dir / "trash" / "chats"
            folder, other = (trash, chats) if chat.in_trash else (chats, trash)
            sql = "SELECT * FROM messages WHERE project_dirname = ? AND chat_number = ? ORDER BY message_number"
            messages = [message_from_row(row) for row in conn.execute(sql, astuple(chat_key))]
            text = chat_text(chat.shown_title, chat_key.chat_number, messages)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{chat_key.chat_number}.txt").write_text(text)
            (other / f"{chat_key.chat_number}.txt").unlink(missing_ok=True)
