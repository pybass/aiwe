"""The chat of taskwe: the agent that answers each user there, and the answers the agents write."""

import http.client
import secrets
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, override
from urllib.parse import urlsplit

from aiwe.core.config import Config
from aiwe.core.db.models import TaskweAgent
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.agent.contract import AgentRunResult, Kill, McpServer
from aiwe.core.features.taskwe.answer import AnswerRun, TaskweAnswer
from aiwe.core.features.taskwe.connection import TaskweConnection
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core

# In seconds, from the message on. The token of the user, which taskwe sends with the message, lives as long.
ANSWER_TIME_LIMIT = 5 * 60


@dataclass(frozen=True)
class TaskweState:
    """Whether taskwe answers at the address the admin set; asked of taskwe at every call, never stored."""

    url: str | None  # the address of the table `taskwe` in `config.toml`; None = taskwe is not set, or the file is wrong
    problem: str | None  # why taskwe does not answer there as itself, or why the file is wrong; None = it does, or it is not set


class TaskweService(Service):
    """Owner of `taskwe_agents`, and of the threads in which agents answer the users of the taskwe of `config.toml`.

    taskwe keeps the chat. Here is only the latest answer to each user, in memory: a restart of the app forgets it. No
    run is recorded: every other agent can read the database, and the talk is private.
    """

    def __init__(self, core: Core) -> None:
        super().__init__(core)
        self._lock = threading.Lock()  # guards the field below
        self._runs: dict[str, AnswerRun] = {}  # by username: the run of the latest answer to the user

    @override
    def on_stop(self) -> None:
        """Kill every agent that writes, and wait until it is gone: it would go on after the app."""
        with self._lock:
            runs = [run for run in self._runs.values() if run.result is None]
            for run in runs:
                run.stop("the app stopped while the agent wrote")
        for run in runs:
            if run.thread is not None:
                run.thread.join()

    def set_connection(self, url: str, token: str) -> None:
        """Write *url* and *token* in the table `taskwe` of `config.toml`, used from the next request on.

        Both empty remove the table, which turns taskwe off. The spaces around each are dropped. An answer that is being
        written goes on with the address it started with. InvalidOperationError when the file would not load: an
        address that is not `http` or `https` with a host and maybe a port, a token with a space or a letter outside
        ASCII, only one of the two given, or a file that is wrong already.
        """
        try:
            Config.save_service(self.core.data_dir, "taskwe", url.strip(), token.strip())
        except ValueError as e:
            raise InvalidOperationError(str(e)) from e

    def get_state(self) -> TaskweState:
        """Whether taskwe answers at its address: its MCP server must refuse a call with no token, as it does.

        The shared token is not checked: only taskwe sends it. The call may wait seconds: 5 for each step of the
        connection.
        """
        try:
            taskwe = self._find_taskwe()
        except InvalidOperationError as e:
            return TaskweState(None, str(e))
        if taskwe is None:
            return TaskweState(None, None)
        address = urlsplit(taskwe.url)
        connection_type = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(address.netloc, timeout=5)
        try:
            connection.request("POST", "/mcp", b"{}", {"Content-Type": "application/json"})
            status = connection.getresponse().status
        except OSError, http.client.HTTPException:
            return TaskweState(taskwe.url, f"taskwe does not answer at {taskwe.url}")
        finally:
            connection.close()
        if status != 401:
            return TaskweState(taskwe.url, f"{taskwe.url}/mcp answered {status}, not 401 as taskwe does: is taskwe there?")
        return TaskweState(taskwe.url, None)

    def is_shared_token(self, token: str) -> bool:
        """Whether *token* is the one the app shares with taskwe; False while taskwe is not set or `config.toml` is wrong.

        A wrong file is no error here: taskwe calls before any check, and the message of the file would show it the
        path of the file and its keys.
        """
        try:
            taskwe = self._find_taskwe()
        except InvalidOperationError:
            return False
        return taskwe is not None and secrets.compare_digest(taskwe.token.encode(), token.encode())

    def list_agents(self) -> dict[str, TaskweAgent | None]:
        """Every user of the app, by username, with the agent that answers them in taskwe; None for a user with none."""
        rows = self.core.db.conn.execute("SELECT * FROM taskwe_agents").fetchall()
        agents = {row["username"]: TaskweAgent.from_row(row) for row in rows}
        return {user.username: agents.get(user.username) for user in self.core.services.user.list_users()}

    def find_agent(self, username: str) -> TaskweAgent | None:
        """The agent that answers user *username* in taskwe; None when none is set, and for a name no user has."""
        row = self.core.db.conn.execute("SELECT * FROM taskwe_agents WHERE username = ?", (username,)).fetchone()
        return None if row is None else TaskweAgent.from_row(row)

    def set_agent(self, username: str, agent_name: str, model: str, effort: str | None) -> None:
        """Have agent *agent_name* answer user *username* in taskwe, with *model* and *effort*, in place of the one that did.

        An answer that is being written goes on. InvalidOperationError for an agent that is not open to the user, and for
        a model or an effort `AgentService.ensure_offered` refuses. NotFoundError for a name no agent has.
        """
        self.core.services.agent.get_agent(agent_name)
        self.core.services.agent.ensure_offered(agent_name, model, effort)
        with self.core.db.transaction() as conn:
            if not self.core.services.agent.is_open(agent_name, username):
                raise InvalidOperationError(f"{agent_name} is not open to {username}: open it on the page of the agent first")
            sql = "INSERT OR REPLACE INTO taskwe_agents (username, agent_name, model, effort) VALUES (?, ?, ?, ?)"
            conn.execute(sql, (username, agent_name, model, effort))

    def remove_agent(self, username: str) -> None:
        """Close the chat of taskwe to user *username*; a user with no agent there is a no-op."""
        with self.core.db.transaction() as conn:
            conn.execute("DELETE FROM taskwe_agents WHERE username = ?", (username,))

    def start_answer(self, username: str, user_token: str, instructions: str, prompt: str) -> None:
        """Have the agent of user *username* answer *prompt* by *instructions*, and return at once.

        The agent has only the tools of taskwe, and calls them with *user_token*. `get_answer` follows the answer, which
        takes the place of the one before it. InvalidOperationError when taskwe is not set, for a user with no agent, and
        while the agent writes the answer before.
        """
        taskwe = self._find_taskwe()
        if taskwe is None:
            raise InvalidOperationError("taskwe is not set: the admin sets it on the taskwe page of Admin")
        mcp_server = McpServer("taskwe", f"{taskwe.url}/mcp", user_token)
        # A transaction though it only reads: no agent gets a new name between the read and the start of the run.
        with self.core.db.transaction(), self._lock:
            agent = self.find_agent(username)
            if agent is None:
                raise InvalidOperationError(f"no agent answers {username} in taskwe: the admin of aiwe sets one")
            last = self._runs.get(username)
            if last is not None and last.result is None:
                raise InvalidOperationError(f"the agent still writes the last answer to {username}")
            run = AnswerRun(agent.agent_name)
            args = (run, agent, instructions, prompt, mcp_server)
            run.thread = threading.Thread(target=self._write, args=args, name=f"taskwe-{username}")
            run.thread.start()
            self._runs[username] = run  # after the start: a thread that did not start would leave the answer `writing`

    def get_answer(self, username: str) -> TaskweAnswer:
        """Where the latest answer to user *username* is now; NotFoundError when the app knows none, as after its restart."""
        with self._lock:
            run = self._runs.get(username)
            if run is None:
                raise NotFoundError(f"no answer to {username}: aiwe was restarted, or got no message")
            return run.answer()

    def is_writing(self, agent_name: str) -> bool:
        """Whether agent *agent_name* writes an answer to a user of taskwe now."""
        with self._lock:
            return any(run.agent_name == agent_name and run.result is None for run in self._runs.values())

    def stop_answer(self, username: str) -> None:
        """End the agent that answers user *username*, and return at once; nothing happens when none writes.

        The answer is `writing` until the agent is gone, seconds at most, and then `failed`.
        """
        with self._lock:
            run = self._runs.get(username)
            if run is not None and run.result is None:
                run.stop("stopped by the user")

    def _find_taskwe(self) -> TaskweConnection | None:
        """The taskwe of `config.toml`, read now; None while it is not set. InvalidOperationError when the file is wrong."""
        try:
            return Config.load(self.core.data_dir).taskwe
        except ValueError as e:
            raise InvalidOperationError(str(e)) from e

    def _write(self, run: AnswerRun, agent: TaskweAgent, instructions: str, prompt: str, mcp_server: McpServer) -> None:
        """The body of the thread of *run*: have *agent* write the answer within the time limit, and keep what it gave."""

        def spawned(kill: Kill) -> None:
            with self._lock:
                run.kill = kill
                if run.stop_reason is not None:  # the stop came before the agent started, and found nothing to kill
                    kill()

        def time_out() -> None:
            with self._lock:
                if run.result is None:
                    run.stop(f"no answer in {ANSWER_TIME_LIMIT // 60} minutes")

        timer = threading.Timer(ANSWER_TIME_LIMIT, time_out)
        timer.daemon = True  # an app that exits meanwhile does not wait for it
        try:
            timer.start()
            result = self.core.services.agent.run_isolated_agent(
                agent.agent_name, instructions, prompt, agent.model, agent.effort, mcp_server, spawned
            )
        except Exception as e:  # any failure: the answer must never stay `writing`
            result = AgentRunResult(text=None, error=f"{type(e).__name__}: {e}", agent_session_id=None)
            raise
        finally:
            timer.cancel()
            with self._lock:
                run.result = result
