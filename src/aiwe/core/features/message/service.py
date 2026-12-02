"""The messages of a chat: a message of the user to an agent, and the answers of agents to the user and to each other."""

import json
import secrets
import sqlite3
import threading
from dataclasses import asdict, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, BinaryIO, override

from aiwe.core.db.models import Answer, Chat, FileChange, Message, Proposal, UserMessage, message_from_row
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.agent.contract import AgentAnswer, AgentStep, Kill, Send
from aiwe.core.features.file.folder import make_aiwe_dir, save_upload
from aiwe.core.features.message.chat_text import chat_text
from aiwe.core.features.message.prompt import build_prompt, with_attachments
from aiwe.core.features.message.writing import MessageWriting
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core

_STOPPED = "the app stopped while the agent wrote"
# The row of a proposal with what `Proposal.from_row` reads beside it: the name of its user.
_SELECT_PROPOSAL = "SELECT proposals.*, users.username FROM proposals JOIN users ON users.id = proposals.user_id"


class MessageService(Service):
    """Owner of the `messages` and `proposals` tables, and of the threads in which the agents write their answers.

    An agent writes outside any request: `send_message` and `ask` return at once, and the answer says how the writing
    goes.
    """

    def __init__(self, core: Core) -> None:
        super().__init__(core)
        self._lock = threading.Lock()  # guards the field below
        self._writings: dict[int, MessageWriting] = {}  # every answer an agent writes now, by the id of the answer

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
        for row in self.core.db.conn.execute("SELECT id FROM chats").fetchall():
            self.write_chat_file(row["id"])

    @override
    def on_stop(self) -> None:
        """Kill every agent that writes, then wait until its answer is stored: the database closes next."""
        with self._lock:
            writings = list(self._writings.values())
            for writing in writings:
                self._stop(writing, _STOPPED)
        for writing in writings:
            writing.thread.join()

    def send_message(self, chat_id: int, user_id: int, agent_id: int, text: str, files: list[tuple[str, BinaryIO]]) -> None:
        """Add the message of user *user_id* to the chat, with *text* as given, and have agent *agent_id* answer it.

        The message keeps its user: `list_author_ids` gives the users an answer was written for. The call returns at
        once: the answer is `writing` from now on, and the agent writes it in a thread, with the model and the effort
        set for it in the chat. An agent that still writes an answer to the user in this chat starts no second one: the
        message goes into the run that goes on. *files* come each as its name and its open file. They are saved in the
        uploads of the project once the first checks pass, so a message refused later leaves them there. The text file
        of the chat is written again at once, with the message in it and without the answer.

        InvalidOperationError for a message the app refuses: an empty text, a chat in the trash, a bad file name, or an
        agent that cannot take the message now. NotFoundError for an id no chat has, or an id no agent has.
        """
        self._send(self._get_chat_outside_trash(chat_id).project_slug, chat_id, user_id, agent_id, text, files, None, {})

    def create_chat_with_message(
        self,
        project_slug: str,
        user_id: int,
        agent_id: int,
        text: str,
        files: list[tuple[str, BinaryIO]],
        model_settings: dict[int, tuple[str, str | None]],
    ) -> Chat:
        """Add a chat to the project with the message of user *user_id* as its first, and have agent *agent_id* answer it.

        The message is sent as `send_message` sends one. *model_settings* is what agents write with in the chat, by
        agent id: the model and the effort, as `AgentService.set_model_setting` takes them. The chat, its settings and
        the message are stored in one transaction: a message that is refused leaves no chat.

        The errors of `send_message` and of `AgentService.set_model_setting`. NotFoundError also for a slug no project
        has.
        """
        chat_id = self._send(project_slug, None, user_id, agent_id, text, files, None, model_settings)
        return self.core.services.chat.get_chat(chat_id)

    def send_proposal(self, proposal_id: int, user_id: int, agent_id: int, text: str, files: list[tuple[str, BinaryIO]]) -> None:
        """Send *text* to agent *agent_id* as the message of user *user_id*, and delete proposal *proposal_id*.

        The message goes to the chat of the proposal as `send_message` sends one, and keeps no link to the proposal.
        It gets the files of the proposal that are still in the uploads, then *files*. The message is stored and the
        proposal deleted in one transaction: a send that is refused leaves the proposal, and of two sends of one
        proposal one passes.

        The errors of `send_message`. NotFoundError also for an id no proposal has.
        """
        proposal = self.get_proposal(proposal_id)
        project_slug = self._get_chat_outside_trash(proposal.chat_id).project_slug
        self._send(project_slug, proposal.chat_id, user_id, agent_id, text, files, proposal, {})

    def ask(self, token: str, agent_id: int, text: str) -> Answer:
        """Have agent *agent_id* answer the question *text* of the agent that holds *token*, and return that answer.

        The call returns at once, with the answer `writing`: the asked agent writes it in a thread, with the model and
        the effort set for it in the chat and no token of its own, so it asks no one. *token* is what a run of an agent got to
        write an answer to the user; the new answer belongs to that answer.

        InvalidOperationError for a token no agent that may still ask holds, an empty text, the asking agent itself,
        or an agent that writes in the chat now. NotFoundError for an id no agent has.
        """
        if not text.strip():
            raise InvalidOperationError("the question is empty")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._lock:
            parent = self._asking_answer(token)
            agent = self.core.services.agent.get_agent(agent_id)
            if agent.id == parent.agent_id:
                raise InvalidOperationError("you cannot ask yourself")
            with self.core.db.transaction() as conn:
                # One agent has one session of its CLI in a chat, and two runs would resume it at once.
                sql = "SELECT 1 FROM messages WHERE chat_id = ? AND agent_id = ? AND finished_at IS NULL"
                if conn.execute(sql, (parent.chat_id, agent.id)).fetchone() is not None:
                    raise InvalidOperationError(f"{agent.name} writes in this chat now: ask it again when it has finished")
                model, effort = self.core.services.agent.get_model_setting(agent.id, chat_id=parent.chat_id).used()
                sql = (
                    "INSERT INTO messages (chat_id, kind, parent_answer_id, question, agent_id, model, effort, created_at)"
                    " VALUES (?, 'answer', ?, ?, ?, ?, ?, ?) RETURNING id"
                )
                message_id = int(conn.execute(sql, (parent.chat_id, parent.id, text, agent.id, model, effort, now)).fetchone()[0])
            self._start_writing(message_id, parent.chat_id, agent.id, parent.id)
        return self._get_asked_answer(parent.id, message_id)

    def get_asking_answer(self, token: str) -> Answer:
        """The answer to the user that the agent that holds *token* writes now.

        InvalidOperationError for a token no agent that may still act holds: the token is wrong, the agent is gone, or
        it is being stopped.
        """
        with self._lock:
            return self._asking_answer(token)

    def list_author_ids(self, message_id: int) -> list[int | None]:
        """The users who wrote the messages that answer *message_id* answers: the one it replies to, then those added to it.

        None stands for a user deleted since. Empty for a message that is not an answer to the user.
        """
        sql = (
            "SELECT user_id FROM messages"
            " WHERE id = (SELECT reply_to_id FROM messages WHERE id = ?) OR added_to_id = ? ORDER BY id"
        )
        return [row["user_id"] for row in self.core.db.conn.execute(sql, (message_id, message_id))]

    def get_asked_answer(self, token: str, message_id: int) -> Answer:
        """Answer *message_id* to a question of the agent that holds *token*, to follow it after `ask`.

        InvalidOperationError for a token no agent that may still ask holds. NotFoundError for an id that is not an
        answer to a question of that agent.
        """
        with self._lock:
            parent = self._asking_answer(token)
        return self._get_asked_answer(parent.id, message_id)

    def drop_ask(self, token: str, message_id: int) -> None:
        """Stop the agent that writes answer *message_id* to a question of the agent that holds *token*.

        For an asking agent that no longer waits for the answer. The call returns at once; the answer then fails with
        that as the reason. Nothing happens to an answer that is final. InvalidOperationError for a token no agent
        that may still ask holds. NotFoundError for an id that is not an answer to a question of that agent.
        """
        answer = self.get_asked_answer(token, message_id)
        with self._lock:
            writing = self._writings.get(answer.id)
            if writing is not None:
                self._stop(writing, "the agent that asked stopped waiting for the answer")

    def name_chat(self, token: str, title: str) -> None:
        """Give the chat of the agent that holds *token* its first title, *title*.

        *token* is what a run of an agent got to write an answer to the user. InvalidOperationError for a token no
        agent that may still act holds, an empty title, or a chat that has a title: an agent names a chat once.
        """
        with self._lock:
            chat_id = self._asking_answer(token).chat_id
        self.core.services.chat.name_chat(chat_id, title)

    def list_messages(self, chat_id: int) -> list[UserMessage | Answer]:
        """The messages of the user in the chat and the answers to them, in the order of the chat.

        The answers of the agents to each other are left out: `list_talk` gives them.
        """
        sql = "SELECT * FROM messages WHERE chat_id = ? AND parent_answer_id IS NULL ORDER BY id"
        return [message_from_row(row) for row in self.core.db.conn.execute(sql, (chat_id,))]

    def list_talk(self, message_id: int) -> list[Answer]:
        """The answers to what the agent of answer *message_id* asked while it wrote that answer, each with its question.

        In the order they were asked. Empty for an answer whose agent asked no one, and for any other message.
        NotFoundError for an id no message has.
        """
        self.get_message(message_id)
        rows = self.core.db.conn.execute("SELECT * FROM messages WHERE parent_answer_id = ? ORDER BY id", (message_id,))
        return [Answer.from_row(row) for row in rows]

    def get_message(self, message_id: int) -> Message:
        """Message *message_id*, as the class of its kind; NotFoundError for an id no message has."""
        row = self.core.db.conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"message {message_id} not found")
        return message_from_row(row)

    def list_steps(self, message_id: int) -> list[AgentStep]:
        """What the agent has done so far to write answer *message_id*, in order; empty unless an agent writes it now.

        NotFoundError for an id no message has.
        """
        self.get_message(message_id)
        with self._lock:
            writing = self._writings.get(message_id)
            return [] if writing is None else list(writing.steps)

    def stop_message(self, message_id: int) -> None:
        """Stop the agent that writes answer *message_id* and the agents it asked, and return at once.

        Each answer is `writing` until its agent is gone. It then fails with the user's stop as the reason. Nothing
        happens to a message no agent writes now. NotFoundError for an id no message has.
        """
        self.get_message(message_id)
        with self._lock:
            for written_id, writing in self._writings.items():
                if message_id in (written_id, writing.parent_answer_id):
                    self._stop(writing, "stopped by the user")

    def list_proposals(self, chat_id: int) -> list[Proposal]:
        """The proposals that wait in the chat, the oldest first."""
        rows = self.core.db.conn.execute(f"{_SELECT_PROPOSAL} WHERE proposals.chat_id = ? ORDER BY proposals.id", (chat_id,))
        return [Proposal.from_row(row) for row in rows]

    def get_proposal(self, proposal_id: int) -> Proposal:
        """Proposal *proposal_id*; NotFoundError for an id no proposal has, such as one that was sent or deleted."""
        row = self.core.db.conn.execute(f"{_SELECT_PROPOSAL} WHERE proposals.id = ?", (proposal_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"proposal {proposal_id} not found")
        return Proposal.from_row(row)

    def create_proposal(self, chat_id: int, user_id: int, text: str, files: list[tuple[str, BinaryIO]]) -> None:
        """Add a proposal of user *user_id* to the chat, with *text* as given: a message for another user to send.

        No agent gets it, and the text file of the chat does not hold it. *files* come each as its name and its open
        file, and are saved in the uploads of the project at once, as `send_message` saves the files of a message.

        InvalidOperationError for an empty text, a chat in the trash, or a bad file name. NotFoundError for an id no
        chat has.
        """
        if not text.strip():
            raise InvalidOperationError("the proposal is empty")
        root = self.core.projects_dir / self._get_chat_outside_trash(chat_id).project_slug
        attachments = json.dumps([save_upload(root, name, file) for name, file in files], ensure_ascii=False)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self.core.db.transaction() as conn:
            # The trash is checked again, by the insert itself: the chat may have gone there while the files were saved.
            sql = (
                "INSERT INTO proposals (chat_id, user_id, text, attachments, created_at)"
                " SELECT id, ?, ?, ?, ? FROM chats WHERE id = ? AND NOT in_trash"
            )
            if conn.execute(sql, (user_id, text, attachments, now, chat_id)).rowcount == 0:
                raise InvalidOperationError("the chat is in the trash: restore it first")

    def create_chat_with_proposal(self, project_slug: str, user_id: int, text: str, files: list[tuple[str, BinaryIO]]) -> Chat:
        """Add a chat to the project with a proposal of user *user_id* as the first thing written there.

        The proposal is as `create_proposal` writes one. The chat and the proposal are stored in one transaction: a
        proposal that is refused leaves no chat.

        InvalidOperationError for an empty text or a bad file name. NotFoundError for a slug no project has.
        """
        if not text.strip():
            raise InvalidOperationError("the proposal is empty")
        project_id = self.core.services.project.get_project(project_slug).id
        root = self.core.projects_dir / project_slug
        attachments = json.dumps([save_upload(root, name, file) for name, file in files], ensure_ascii=False)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self.core.db.transaction() as conn:
            chat_id = self.core.services.chat.create_chat(project_id).id
            sql = "INSERT INTO proposals (chat_id, user_id, text, attachments, created_at) VALUES (?, ?, ?, ?, ?)"
            conn.execute(sql, (chat_id, user_id, text, attachments, now))
        return self.core.services.chat.get_chat(chat_id)

    def update_proposal(self, proposal_id: int, text: str) -> None:
        """Give the proposal the text *text*, as given. Its files stay, and so does the time it was written.

        InvalidOperationError for an empty text or a chat in the trash. NotFoundError for an id no proposal has, such
        as one sent a moment ago.
        """
        if not text.strip():
            raise InvalidOperationError("the proposal is empty")
        with self.core.db.transaction() as conn:
            sql = "UPDATE proposals SET text = ? WHERE id = ? AND NOT (SELECT in_trash FROM chats WHERE id = proposals.chat_id)"
            if conn.execute(sql, (text, proposal_id)).rowcount == 0:
                self.get_proposal(proposal_id)
                raise InvalidOperationError("the chat is in the trash: restore it first")

    def delete_proposal(self, proposal_id: int) -> None:
        """Delete the proposal; its files stay in the uploads.

        NotFoundError for an id no proposal has; InvalidOperationError for a proposal of a chat in the trash.
        """
        with self.core.db.transaction() as conn:
            self._delete_proposal(conn, proposal_id)

    def _get_chat_outside_trash(self, chat_id: int) -> Chat:
        """Chat *chat_id*, for a message or a proposal that is written there.

        NotFoundError for an id no chat has; InvalidOperationError for a chat in the trash, where nobody writes.
        """
        chat = self.core.services.chat.get_chat(chat_id)
        if chat.in_trash:
            raise InvalidOperationError("the chat is in the trash: restore it first")
        return chat

    def _send(
        self,
        project_slug: str,
        chat_id: int | None,
        user_id: int,
        agent_id: int,
        text: str,
        files: list[tuple[str, BinaryIO]],
        proposal: Proposal | None,
        model_settings: dict[int, tuple[str, str | None]],
    ) -> int:
        """Store the message of user *user_id* in chat *chat_id* of project *project_slug*, and have agent *agent_id* answer it.

        The work of `send_message`; gives the id of the chat. None for *chat_id* = the message starts a chat: the
        transaction that stores the message first makes the chat, with *model_settings* as its settings. With
        *proposal*, a proposal of the chat, the message also gets its files, and the proposal is deleted in that
        transaction.
        """
        if not text.strip():
            raise InvalidOperationError("the message is empty")
        root = self.core.projects_dir / project_slug
        agent = self.core.services.agent.get_agent(agent_id)
        # After the checks above, so a message they refuse leaves no file. Not under the lock: a large file takes long.
        attachments = [save_upload(root, name, file) for name, file in files]
        if proposal is not None:
            # Without a file deleted from the uploads since: the agent would look for it.
            attachments = [path for path in proposal.attachments if (root / path).is_file()] + attachments
        stored_attachments = json.dumps(attachments, ensure_ascii=False)
        agent_text = with_attachments(text, attachments)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        # Held from the check to the start of the thread: an answer that is `writing` in the database is in `_writings`.
        with self._lock:
            with self.core.db.transaction() as conn:
                if chat_id is None:
                    # Both services write in this transaction: a refusal below undoes the chat too.
                    chat_id = self.core.services.chat.create_chat(self.core.services.project.get_project(project_slug).id).id
                    for setting_agent_id, setting in model_settings.items():
                        self.core.services.agent.set_model_setting(setting_agent_id, None, chat_id, *setting)
                if proposal is not None:
                    # First: a refusal below undoes it, so the proposal goes only when its message is stored.
                    self._delete_proposal(conn, proposal.id)
                # Two runs of one agent in one chat would resume the same session of its CLI. So a message to an agent
                # that writes there goes into the run that writes.
                sql = "SELECT id, parent_answer_id FROM messages WHERE chat_id = ? AND agent_id = ? AND finished_at IS NULL"
                written = conn.execute(sql, (chat_id, agent_id)).fetchone()
                if written is not None:
                    # That answer goes to the agent that asked, so it cannot answer the user too.
                    if written["parent_answer_id"] is not None:
                        raise InvalidOperationError(
                            f"{agent.name} answers another agent now: send the message again when it has finished"
                        )
                    writing = self._writings[written["id"]]
                    if writing.stop_reason is not None:
                        raise InvalidOperationError(f"{agent.name} is being stopped: send the message again in a moment")
                    sql = (
                        "INSERT INTO messages (chat_id, kind, user_id, added_to_id, text, attachments, created_at)"
                        " VALUES (?, 'user', ?, ?, ?, ?, ?)"
                    )
                    conn.execute(sql, (chat_id, user_id, written["id"], text, stored_attachments, now))
                    # After the insert, which this error undoes: a message the agent got is always stored.
                    if writing.send is not None and not writing.send(agent_text):
                        raise InvalidOperationError(
                            f"{agent.name} takes no more into the answer it writes: send the message again in a moment"
                        )
                    writing.added.append(agent_text)
                else:
                    sql = (
                        "INSERT INTO messages (chat_id, kind, user_id, text, attachments, created_at)"
                        " VALUES (?, 'user', ?, ?, ?, ?) RETURNING id"
                    )
                    user_message_id = int(conn.execute(sql, (chat_id, user_id, text, stored_attachments, now)).fetchone()[0])
                    model, effort = self.core.services.agent.get_model_setting(agent_id, chat_id=chat_id).used()
                    sql = (
                        "INSERT INTO messages (chat_id, kind, reply_to_id, agent_id, model, effort, created_at)"
                        " VALUES (?, 'answer', ?, ?, ?, ?, ?) RETURNING id"
                    )
                    message_id = int(conn.execute(sql, (chat_id, user_message_id, agent_id, model, effort, now)).fetchone()[0])
            if written is None:
                self._start_writing(message_id, chat_id, agent_id, None)  # type: ignore[possibly-undefined]  # set above when `written` is None
        # With the message in it, before any answer: a link to the message leads an agent of another chat to this file.
        self.write_chat_file(chat_id)
        return chat_id

    @staticmethod
    def _delete_proposal(conn: sqlite3.Connection, proposal_id: int) -> None:
        """Delete the proposal in the transaction of *conn*, unless its chat is in the trash.

        NotFoundError for an id no proposal has, such as one sent a moment ago; InvalidOperationError for a proposal
        of a chat in the trash.
        """
        sql = "DELETE FROM proposals WHERE id = ? AND NOT (SELECT in_trash FROM chats WHERE id = proposals.chat_id)"
        if conn.execute(sql, (proposal_id,)).rowcount == 0:
            if conn.execute("SELECT 1 FROM proposals WHERE id = ?", (proposal_id,)).fetchone() is None:
                raise NotFoundError(f"proposal {proposal_id} not found")
            raise InvalidOperationError("the chat is in the trash: restore it first")

    @staticmethod
    def _stop(writing: MessageWriting, reason: str) -> None:
        """Stop the agent of *writing* for *reason*; a reason it already has stays. The lock is held."""
        if writing.stop_reason is None:
            writing.stop_reason = reason
        if writing.kill is not None:
            writing.kill()

    def _asking_answer(self, token: str) -> Answer:
        """The answer whose agent holds *token* and may still act on the app: ask an agent, or name the chat. The lock is held.

        InvalidOperationError when there is none: the token is wrong, the agent is gone, or it is being stopped.
        """
        for message_id, writing in self._writings.items():
            held = writing.token is not None and secrets.compare_digest(writing.token.encode(), token.encode())
            if held and writing.stop_reason is None:
                return Answer.from_row(self.core.db.conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone())
        raise InvalidOperationError("only the agent the user wrote to can do this, and only while it writes its answer")

    def _get_asked_answer(self, parent_answer_id: int, message_id: int) -> Answer:
        """Answer *message_id* to a question asked for answer *parent_answer_id*; NotFoundError when it is not one."""
        sql = "SELECT * FROM messages WHERE id = ? AND parent_answer_id = ?"
        row = self.core.db.conn.execute(sql, (message_id, parent_answer_id)).fetchone()
        if row is None:
            raise NotFoundError(f"answer {message_id} not found")
        return Answer.from_row(row)

    def _start_writing(self, message_id: int, chat_id: int, agent_id: int, parent_answer_id: int | None) -> None:
        """Start the thread in which agent *agent_id* writes answer *message_id*. The lock is held.

        *parent_answer_id* is the answer the question was asked for; None = an answer to the user, whose agent gets a
        token to ask and to name the chat with.
        """
        thread = threading.Thread(target=self._write, args=(message_id, chat_id, agent_id), name=f"message-{message_id}")
        token = secrets.token_urlsafe() if parent_answer_id is None else None
        self._writings[message_id] = MessageWriting(thread, parent_answer_id, token)
        thread.start()

    def _write(self, message_id: int, chat_id: int, agent_id: int) -> None:
        """The body of an agent's thread: have agent *agent_id* write answer *message_id*, and store what it gave.

        Around an answer to the user the project folder is committed: before the agent starts and when it has ended. A
        git error before the agent fails the answer like any other failure here, so the agent does not start. An
        answer to a question is inside the two commits of the answer it was asked for.
        """
        with self._lock:
            to_user = self._writings[message_id].parent_answer_id is None
        try:
            try:
                if to_user:
                    chat = self.core.services.chat.get_chat(chat_id)
                    # What changed outside any answer, such as a file the user edited by hand.
                    self.core.services.git.commit(chat.project_slug, "Changes outside a chat")
                answer = self._run_agent(message_id, chat_id, agent_id)
            except Exception as e:  # any failure, not only the agent's: the answer must never stay `writing`
                failed = AgentAnswer(text=None, error=f"{type(e).__name__}: {e}", session_id=None)
                self._finish(message_id, chat_id, agent_id, failed, to_user)
                raise
            with self._lock:
                reason = self._writings[message_id].stop_reason
            if answer.error is not None and reason is not None:  # killed: its own error would only name the exit code
                answer = replace(answer, error=reason)
            self._finish(message_id, chat_id, agent_id, answer, to_user)
        finally:
            with self._lock:
                del self._writings[message_id]

    def _run_agent(self, message_id: int, chat_id: int, agent_id: int) -> AgentAnswer:
        """Run the agent in the project folder on what it has not seen of the chat, in the session it has there.

        The folder first gets the current `AGENTS.md` and the folders of `.aiwe` an agent writes to.
        """
        conn = self.core.db.conn
        sql = "SELECT projects.slug FROM chats JOIN projects ON projects.id = chats.project_id WHERE chats.id = ?"
        project_slug = conn.execute(sql, (chat_id,)).fetchone()["slug"]
        cwd = self.core.projects_dir / project_slug
        # Before every run: the rules of the server in it may have changed since the last one.
        self.core.services.project.write_agents_md(project_slug)
        aiwe_dir = make_aiwe_dir(cwd)
        # One folder for all the agents of the chat, so an asked agent finds what the asking one left there.
        tmp_dir = aiwe_dir / "scratch" / str(chat_id)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        (aiwe_dir / "drafts").mkdir(exist_ok=True)  # the rules for agents name it as a folder that is there
        # The agent's latest answer with a session, to the user or to a question: that run saw the chat up to there.
        # A failed run that named no session is passed over, so the agent keeps the session it had before.
        sql = (
            "SELECT id, session_id, created_at, error FROM messages"
            " WHERE chat_id = ? AND agent_id = ? AND session_id IS NOT NULL ORDER BY id DESC LIMIT 1"
        )
        seen = conn.execute(sql, (chat_id, agent_id)).fetchone()

        def spawned(kill: Kill, send: Send) -> None:
            with self._lock:
                writing = self._writings[message_id]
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
                steps = self._writings[message_id].steps
                if steps and not steps[-1].done:  # the agent was still on it: this step is what came of it, or what is next
                    steps.pop()
                steps.append(step)

        picked = conn.execute("SELECT model, effort FROM messages WHERE id = ?", (message_id,)).fetchone()
        model, effort = picked["model"], picked["effort"]
        with self._lock:
            token = self._writings[message_id].token
        run_agent = self.core.services.agent.run_agent
        if seen is not None:
            prompt = self._prompt(chat_id, message_id, seen["id"], seen["created_at"], seen["error"])
            session_id = seen["session_id"]
            answer = run_agent(agent_id, message_id, cwd, tmp_dir, prompt, session_id, model, effort, token, spawned, on_step)
            if not answer.session_lost:
                return answer
        # A new session, or the CLI lost the old one before anything ran: the agent gets the whole chat.
        prompt = self._prompt(chat_id, message_id, None, None, None)
        return run_agent(agent_id, message_id, cwd, tmp_dir, prompt, None, model, effort, token, spawned, on_step)

    def _prompt(self, chat_id: int, message_id: int, seen_id: int | None, seen_at: str | None, seen_error: str | None) -> str:
        """What the agent gets to write answer *message_id*: the message or the question it answers, after what it has not seen.

        *seen_id* is the agent's answer whose run saw the chat up to it, *seen_at* its `created_at`; None = the agent
        saw nothing of the chat. *seen_error* is why that answer failed, such as the user's stop; None = it is done.
        """
        conn = self.core.db.conn
        # The answer answers a message of the user, `request`, or a question, which it holds itself. `asking` is the
        # agent that asked the question: the agent of the answer the question was asked for.
        sql = (
            "SELECT request.id, coalesce(request.text, messages.question) AS text,"
            " coalesce(request.attachments, '[]') AS attachments, agents.name AS asking FROM messages"
            " LEFT JOIN messages AS request ON request.id = messages.reply_to_id"
            " LEFT JOIN messages AS parent ON parent.id = messages.parent_answer_id"
            " LEFT JOIN agents ON agents.id = parent.agent_id"
            " WHERE messages.id = ?"
        )
        request = conn.execute(sql, (message_id,)).fetchone()
        # Not seen: all that came after `seen_id`, and an answer another agent was still writing when that run began.
        # `>=` because times are to the second: an answer done in that very second may come twice, never get lost.
        # Only the messages of the user and the answers to them: no agent is given the questions of another agent.
        # `IS NOT` the request: an answer to a question has none, and `!=` with a NULL would drop every row.
        sql = (
            "SELECT messages.text, messages.attachments, agents.name"
            " FROM messages LEFT JOIN agents ON agents.id = messages.agent_id"
            " WHERE messages.chat_id = ? AND messages.id < ? AND messages.id IS NOT ? AND messages.text IS NOT NULL"
            " AND messages.parent_answer_id IS NULL"
            " AND (? IS NULL OR messages.id > ? OR (messages.id < ? AND messages.finished_at >= ?))"
            " AND (messages.added_to_id IS NULL OR messages.added_to_id IS NOT ?)"
            " ORDER BY messages.id"
        )
        # Seen too: what the user added to that answer, when its run got to the end. A run that failed may not have
        # read it, so it comes again: twice at worst, never lost.
        added_seen = seen_id if seen_error is None else None
        values = (chat_id, message_id, request["id"], seen_id, seen_id, seen_id, seen_at, added_seen)
        rows = conn.execute(sql, values).fetchall()
        missed = [(row["name"], with_attachments(row["text"], json.loads(row["attachments"]))) for row in rows]
        new_text = with_attachments(request["text"], json.loads(request["attachments"]))
        # Only the agent that answers the user names the chat: an asked one has no token for it.
        untitled = request["asking"] is None and not self.core.services.chat.get_chat(chat_id).title
        return build_prompt(missed, new_text, seen_error, request["asking"], untitled)

    def _finish(self, message_id: int, chat_id: int, agent_id: int, answer: AgentAnswer, to_user: bool) -> None:
        """Make answer *message_id* final: `done` with the text, or `failed` with the error and the text it has.

        An answer to the user first ends the agents it asked, then commits what changed in the project folder while it
        was written, and keeps the files of that commit. A git error does not change the answer: it is raised after the
        answer is stored with no files, and the next commit takes the changes. The chat of an answer to the user is
        unread from then on. The text file of the chat is written last, with the answer in it.
        """
        changed_files: list[FileChange] = []
        try:
            if to_user:
                # Before the commit, which must hold all they changed. No question comes after: the token is gone.
                with self._lock:
                    self._writings[message_id].token = None
                    asked = [writing for writing in self._writings.values() if writing.parent_answer_id == message_id]
                    for writing in asked:
                        self._stop(writing, "the agent that asked ended its answer first")
                for writing in asked:
                    writing.thread.join()
                chat = self.core.services.chat.get_chat(chat_id)
                # The subject is from the user's message that started the answer: an agent finds a version by what
                # the user asked.
                sql = (
                    "SELECT request.text FROM messages JOIN messages AS request ON request.id = messages.reply_to_id"
                    " WHERE messages.id = ?"
                )
                subject = self.core.db.conn.execute(sql, (message_id,)).fetchone()["text"].strip().splitlines()[0]
                if len(subject) > 72:
                    subject = subject[:71] + "…"
                agent_name = self.core.services.agent.get_agent(agent_id).name
                body = f"Chat: {chat.shown_title} ({chat_id})\nAgent: {agent_name}\nMessage: {message_id}"
                changed_files = self.core.services.git.commit(chat.project_slug, f"{subject}\n\n{body}")
        finally:
            # In `finally`: a git error must not leave the answer `writing`.
            now = datetime.now(UTC).isoformat(timespec="seconds")
            stored_files = json.dumps([asdict(change) for change in changed_files], ensure_ascii=False)
            if to_user:
                # Before the answer is stored: a page that then shows it as ended marks the chat read again.
                self.core.services.chat.mark_unread(chat_id)
            with self.core.db.transaction() as conn:
                sql = "UPDATE messages SET text = ?, error = ?, session_id = ?, finished_at = ?, changed_files = ? WHERE id = ?"
                conn.execute(sql, (answer.text, answer.error, answer.session_id, now, stored_files, message_id))
            self.write_chat_file(chat_id)

    def write_chat_file(self, chat_id: int) -> None:
        """Write chat *chat_id* as text to `.aiwe/chats/<chat_id>.txt` of its project, over the file that is there.

        The file is a copy, for agents to search and for a folder that is copied away from the app. It is made from
        the database each time and never read back. The file of a chat in the trash goes to `.aiwe/trash/chats/`
        instead, which the search of an agent skips. The file the chat has in the other of the two folders is
        deleted. A project whose folder is gone gets no file. NotFoundError for an id no chat has.
        """
        names = {agent.id: agent.name for agent in self.core.services.agent.list_agents()}
        # A transaction though it only reads: one thread at a time reads the chat and writes the file. Of two answers
        # that end at once, the file of the later read then stays. The chat is read inside it too, so the file lands
        # where the chat is by then, in the trash or out of it.
        with self.core.db.transaction() as conn:
            chat = self.core.services.chat.get_chat(chat_id)
            root = self.core.projects_dir / chat.project_slug
            if not root.is_dir():
                return
            aiwe_dir = make_aiwe_dir(root)
            chats, trash = aiwe_dir / "chats", aiwe_dir / "trash" / "chats"
            folder, other = (trash, chats) if chat.in_trash else (chats, trash)
            rows = conn.execute("SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,)).fetchall()
            text = chat_text(chat.shown_title, chat_id, [message_from_row(row) for row in rows], names)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{chat_id}.txt").write_text(text)
            (other / f"{chat_id}.txt").unlink(missing_ok=True)
