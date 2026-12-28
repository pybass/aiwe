"""The agents: adding, changing and deleting one, listing them and their models, what each writes with, checking and running one.

Also the software the app and its agents need on the server, and the update of a CLI.
"""

import json
import os
import re
import shlex
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import asdict, astuple, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, override

from aiwe.core.db.models import Agent, AgentKind, ChatKey, MessageKey, SideChatKey, SideMessageKey
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.agent.adapters import claude_cli, codex_cli
from aiwe.core.features.agent.cli_process import validate_cli_options
from aiwe.core.features.agent.contract import (
    AgentCheck,
    AgentModel,
    AgentRunListener,
    AgentRunResult,
    AgentStep,
    CliUpdate,
    Kill,
    McpServer,
    ModelSetting,
    Send,
)
from aiwe.core.features.agent.software import Software
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core


@dataclass(frozen=True)
class ModelsReload:
    """What a reload of the models gave for one agent; shown to the admin, never stored."""

    agent_name: str
    models: list[AgentModel]  # the list the agent has now: the new one, or the old one when the CLI gave none
    added: list[AgentModel]  # in the new list and not in the old one, by name
    removed: list[AgentModel]  # in the old list and not in the new one, by name
    error: str | None  # why the CLI gave no list; None = it gave one


class AgentService(Service):
    """Owner of `agents`, `agent_access` and `model_settings`, and the one place the kind of an agent becomes its adapter.

    It also holds, in memory, the models the CLI of each agent offers. It asks a CLI in the background at the start
    of the app and when an agent gets a login, and again on a reload by the admin and after an update of the CLI.
    `model_settings` holds which of them an agent writes with: in the app, in a project, in a chat.

    It updates a CLI on the server, and starts no run of it meanwhile.

    It writes the record of how the agents worked, `agent_runs` and `agent_events`, and deletes that of a side chat.
    """

    def __init__(self, core: Core) -> None:
        super().__init__(core)
        self._lock = threading.Lock()  # guards the fields below
        self._models: dict[str, list[AgentModel]] = {}  # by agent name; no entry until the agent's CLI gave its list
        # By agent name: a mark of the latest load of its models. Only that load stores its list, so an older one that
        # ends later cannot replace a newer list.
        self._model_loads: dict[str, object] = {}
        self._cli_uses: Counter[str] = Counter()  # by CLI command: its runs and checks that go on now
        self._updating: set[str] = set()  # the CLI commands being updated now

    @override
    def on_start(self) -> None:
        """Write the `aiwe` command the agents run into `bin/` of the data dir, and ask every agent's CLI for its models."""
        # The `aiwe` an agent runs to ask another agent or to title the chat: this app, whatever else of that name is in
        # the PATH. In a folder of its own: the folder of this Python would also put its `python` before the agent's.
        command = self._bin_dir() / "aiwe"
        command.parent.mkdir(exist_ok=True)
        command.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m aiwe "$@"\n')
        command.chmod(0o700)
        for agent in self.list_agents():
            self._load_models(agent, forget=False)

    def create_agent(self, kind: str, name: str, options: str) -> Agent:
        """Add an agent, open to no user, and return it; the spaces around the name are dropped.

        The first agent of the app becomes its default agent. *options* is what the kind takes, one per line as
        `key=value`. InvalidOperationError for an unknown kind, a name not of lowercase letters, digits and dashes, a
        name another agent has, a line that is not an option, an option given twice, or an option the kind cannot hold.
        """
        if kind not in AgentKind:
            raise InvalidOperationError(f"unknown agent kind {kind}")
        name = name.strip()
        stored_options = self._stored_options(AgentKind(kind), options)
        with self.core.db.transaction() as conn:
            self._validate_name(name)
            sql = """
                INSERT INTO agents (name, kind, options, is_default, created_at)
                VALUES (?, ?, ?, NOT EXISTS (SELECT 1 FROM agents), ?)
            """
            conn.execute(sql, (name, kind, stored_options, datetime.now(UTC).isoformat(timespec="seconds")))
        agent = self.get_agent(name)
        self._load_models(agent, forget=False)
        return agent

    def update_agent(self, agent_name: str, new_name: str, options: str) -> None:
        """Give agent *agent_name* the name *new_name* and the options, by the rules of `create_agent`; its kind stays.

        *options* takes the place of all the options the agent has. With a new name, every row that names the agent
        gets it, and the text file of every chat it wrote in is written again. NotFoundError for a name no agent has;
        InvalidOperationError for a new name not of lowercase letters, digits and dashes, one another agent has, a new
        name while the agent writes an answer, whose thread holds the name, a line that is not an option, an option
        given twice, or an option the kind cannot hold.
        """
        new_name = new_name.strip()
        with self.core.db.transaction() as conn:
            old = self.get_agent(agent_name)
            if new_name != agent_name:
                self._validate_name(new_name)
                sql = (
                    "SELECT 1 FROM messages WHERE agent_name = :agent_name AND finished_at IS NULL UNION ALL"
                    " SELECT 1 FROM side_messages JOIN side_chats USING (project_dirname, chat_number, side_chat_number)"
                    " WHERE agent_name = :agent_name AND finished_at IS NULL"
                )
                writes = conn.execute(sql, {"agent_name": agent_name}).fetchone() is not None
                if writes or self.core.services.taskwe.is_writing(agent_name):
                    raise InvalidOperationError(f"{agent_name} writes an answer now: rename it when it has finished")
            stored_options = self._stored_options(old.kind, options)
            # `ON UPDATE CASCADE` gives the new name to every row that holds the old one.
            conn.execute("UPDATE agents SET name = ?, options = ? WHERE name = ?", (new_name, stored_options, agent_name))
        agent = self.get_agent(new_name)
        new_login = agent.options != old.options  # another login may offer other models
        reload = new_login
        if new_name != agent_name:
            with self._lock:
                self._model_loads.pop(agent_name, None)  # a list still on its way would come under the old name
                if agent_name in self._models:
                    self._models[new_name] = self._models.pop(agent_name)
                else:
                    reload = True
            # The text file of a chat names the agents that wrote in it.
            sql = "SELECT DISTINCT project_dirname, chat_number FROM messages WHERE agent_name = ?"
            for row in self.core.db.conn.execute(sql, (new_name,)).fetchall():
                self.core.services.message.write_chat_file(ChatKey(row["project_dirname"], row["chat_number"]))
        if reload:
            self._load_models(agent, forget=new_login)

    def set_default_agent(self, agent_name: str) -> None:
        """Make agent *agent_name* the default agent of the app, in place of the one that was.

        NotFoundError for a name no agent has.
        """
        with self.core.db.transaction() as conn:
            self.get_agent(agent_name)
            conn.execute("UPDATE agents SET is_default = (name = ?)", (agent_name,))

    def delete_agent(self, agent_name: str) -> None:
        """Delete the app's record of agent *agent_name*; the folder and the login of its CLI stay on the server.

        NotFoundError for a name no agent has; InvalidOperationError for an agent with a message in a chat or with a side
        chat, and for the default agent of the app while it has another agent.
        """
        with self.core.db.transaction() as conn:
            # While the app has agents, one of them is the default.
            sql = "SELECT 1 FROM agents WHERE name = ? AND is_default AND (SELECT count(*) FROM agents) > 1"
            if conn.execute(sql, (agent_name,)).fetchone() is not None:
                raise InvalidOperationError("the default agent cannot be deleted: make another agent the default first")
            # Its messages and its side chats name it, and a page shows who wrote each answer.
            sql = (
                "SELECT 1 FROM messages WHERE agent_name = :agent_name"
                " UNION ALL SELECT 1 FROM side_chats WHERE agent_name = :agent_name"
            )
            if conn.execute(sql, {"agent_name": agent_name}).fetchone() is not None:
                raise InvalidOperationError("an agent that wrote in a chat cannot be deleted")
            if conn.execute("DELETE FROM agents WHERE name = ?", (agent_name,)).rowcount == 0:
                raise NotFoundError(f"agent {agent_name} not found")
        with self._lock:
            self._models.pop(agent_name, None)
            self._model_loads.pop(agent_name, None)

    def list_agents(self) -> list[Agent]:
        """Every agent, by name."""
        return [Agent.from_row(row) for row in self.core.db.conn.execute("SELECT * FROM agents ORDER BY name")]

    def get_agent(self, agent_name: str) -> Agent:
        """Agent *agent_name*, with its options; NotFoundError for a name no agent has."""
        row = self.core.db.conn.execute("SELECT * FROM agents WHERE name = ?", (agent_name,)).fetchone()
        if row is None:
            raise NotFoundError(f"agent {agent_name} not found")
        return Agent.from_row(row)

    def find_agent(self, name: str) -> Agent | None:
        """The agent named *name*, without regard to the case of its letters and the spaces around it; None when no agent is."""
        row = self.core.db.conn.execute("SELECT * FROM agents WHERE name = ?", (name.strip().lower(),)).fetchone()
        return None if row is None else Agent.from_row(row)

    def list_access(self, agent_name: str) -> dict[str, bool]:
        """Every user of the app, by username, with whether agent *agent_name* is open to them.

        NotFoundError for a name no agent has.
        """
        self.get_agent(agent_name)
        sql = """
            SELECT users.username, agent_name IS NOT NULL AS is_open FROM users
            LEFT JOIN agent_access ON agent_access.username = users.username AND agent_name = ?
            ORDER BY users.username
        """
        return {row["username"]: bool(row["is_open"]) for row in self.core.db.conn.execute(sql, (agent_name,))}

    def set_access(self, agent_name: str, username: str, allowed: bool) -> None:
        """Open agent *agent_name* to user *username*, or close it when not *allowed*; a call that changes nothing is a no-op.

        An answer the agent writes for that user goes on. NotFoundError for a name no agent has, or an unknown user.
        """
        with self.core.db.transaction() as conn:
            self.get_agent(agent_name)
            if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is None:
                raise NotFoundError(f"user {username} not found")
            if allowed:
                conn.execute("INSERT OR IGNORE INTO agent_access (agent_name, username) VALUES (?, ?)", (agent_name, username))
            else:
                conn.execute("DELETE FROM agent_access WHERE agent_name = ? AND username = ?", (agent_name, username))

    def is_open(self, agent_name: str, username: str) -> bool:
        """Whether agent *agent_name* is open to user *username*: whether that user may write to it."""
        sql = "SELECT 1 FROM agent_access WHERE agent_name = ? AND username = ?"
        return self.core.db.conn.execute(sql, (agent_name, username)).fetchone() is not None

    def list_open_agents(self, username: str) -> list[Agent]:
        """The agents open to user *username*, by name."""
        sql = "SELECT agents.* FROM agents JOIN agent_access ON agent_name = name WHERE username = ? ORDER BY name"
        return [Agent.from_row(row) for row in self.core.db.conn.execute(sql, (username,))]

    def check_agent(self, agent_name: str) -> AgentCheck:
        """Check that agent *agent_name* works, which may take a minute; a failed check is a result, not an error.

        The agent answers one short prompt, with its login and the options its runs get: a real run, which spends
        a little of the account's limit. NotFoundError for a name no agent has; InvalidOperationError while the CLI of
        the agent is being updated.
        """
        agent = self.get_agent(agent_name)
        cli = self._cli(agent.kind)
        with self._cli_use(cli) as allowed:
            if not allowed:
                raise InvalidOperationError(f"{cli} is being updated: check the agent when it has finished")
            match agent.kind:
                case AgentKind.CLAUDE_CLI:
                    return claude_cli.check(agent)
                case AgentKind.CODEX_CLI:
                    return codex_cli.check(agent)

    def update_cli(self, cli: str) -> CliUpdate:
        """Update CLI *cli*, `claude` or `codex`, on the server by its own command, then ask its agents for their models.

        It takes up to 10 minutes, and the models up to a minute more. Meanwhile no run, check or load of models
        starts that CLI: a run fails at once and tells why. The command replaces the CLI for every user of the
        server's account. A failed update is a result, and the models are asked again anyway. NotFoundError for
        another name; InvalidOperationError while an agent of the CLI writes or is checked, and while it is being
        updated.
        """
        match cli:
            case "claude":
                update = claude_cli.update
            case "codex":
                update = codex_cli.update
            case _:
                raise NotFoundError(f"the app does not update {cli}")
        with self._lock:
            if cli in self._updating:
                raise InvalidOperationError(f"{cli} is being updated now")
            if self._cli_uses[cli]:
                raise InvalidOperationError(f"agents of {cli} work now: update later")
            self._updating.add(cli)
        try:
            result = update()
        finally:
            with self._lock:
                self._updating.discard(cli)
        self._load_models_and_wait([agent for agent in self.list_agents() if self._cli(agent.kind) == cli])
        return result

    def reload_models(self) -> list[ModelsReload]:
        """Ask the CLI of every agent for its models again, wait for the answers, and tell for each agent what changed.

        It takes seconds, a minute at most. An agent keeps its list until the new one comes, and when its CLI gives
        none, so a run started meanwhile writes with the setting it would have had. InvalidOperationError while a CLI
        is being updated.
        """
        with self._lock:
            if self._updating:
                raise InvalidOperationError(f"{', '.join(sorted(self._updating))} is being updated: reload when it has finished")
        return self._load_models_and_wait(self.list_agents())

    def list_models(self, agent_name: str) -> list[AgentModel]:
        """The models the CLI of agent *agent_name* offers its login, as the CLI said when the app last asked it.

        Empty until the CLI answers, when it gave no list, and for a name no agent has.
        """
        with self._lock:
            return self._models.get(agent_name, [])

    def get_model_setting(self, agent_name: str, scope: ChatKey | str | None = None) -> ModelSetting:
        """What agent *agent_name* writes with in *scope*: a chat by its key, a project by its dirname, or None for the app.

        The default of a chat is the setting of its project, then of the app, then the choice of the CLI; the default
        of a project starts at the app. A stored setting whose model or effort the CLI does not offer now is passed
        over, the scope's own too. NotFoundError for a key no chat has.
        """
        # `project_dirname` and `chat_number` of a row, from this scope to the widest.
        scopes: list[tuple[str | None, int | None]] = [(None, None)]
        if isinstance(scope, ChatKey):
            self.core.services.chat.get_chat(scope)
            scopes = [astuple(scope), (scope.project_dirname, None), (None, None)]
        elif scope is not None:
            scopes = [(scope, None), (None, None)]
        models = self.list_models(agent_name)
        offered = {(m.name, m_effort) for m in models for m_effort in m.effort_choices()}
        sql = "SELECT model, effort FROM model_settings WHERE agent_name = ? AND project_dirname IS ? AND chat_number IS ?"
        rows = [self.core.db.conn.execute(sql, (agent_name, *columns)).fetchone() for columns in scopes]
        stored = [None if row is None else (row["model"], row["effort"]) for row in rows]
        own, *wider = [setting if setting in offered else None for setting in stored]
        model, effort = own or (None, None)
        start = next((m for m in models if m.is_default), models[0] if models else None)
        cli_choice = (None, None) if start is None else (start.name, start.start_effort())
        default_model, default_effort = next((setting for setting in wider if setting is not None), cli_choice)
        return ModelSetting(models, model, effort, default_model, default_effort)

    def get_new_chat_model_setting(self, agent_name: str, project_dirname: str) -> ModelSetting:
        """What agent *agent_name* writes with in a chat of project *project_dirname* that is not made yet.

        Such a chat sets nothing itself, and its default is what the project gives: the setting of the project, else
        of the app, else the choice of the CLI.
        """
        setting = self.get_model_setting(agent_name, project_dirname)
        return ModelSetting(setting.models, None, None, *setting.used())

    def set_model_setting(self, agent_name: str, scope: ChatKey | str | None, model: str | None, effort: str | None) -> None:
        """Set what agent *agent_name* writes with in *scope*: a chat by its key, a project by its dirname, or None for the app.

        *model* is one of `list_models`, and *effort* one of its levels, or None for a model that has none. None for
        *model* takes the setting of the scope away, and *effort* is not used: the agent writes there with the default
        again. NotFoundError for a name no agent has, or a key no chat has; InvalidOperationError for a model the
        agent's CLI does not offer, or an effort that is not a level of the model.
        """
        self.get_agent(agent_name)
        if isinstance(scope, ChatKey):
            self.core.services.chat.get_chat(scope)
        if model is not None:
            self.ensure_offered(agent_name, model, effort)
        # `agent_name`, `project_dirname` and `chat_number` of the row: the row of a chat names its project too.
        row = (agent_name, *(astuple(scope) if isinstance(scope, ChatKey) else (scope, None)))
        with self.core.db.transaction() as conn:
            conn.execute("DELETE FROM model_settings WHERE agent_name = ? AND project_dirname IS ? AND chat_number IS ?", row)
            if model is not None:
                sql = (
                    "INSERT INTO model_settings (agent_name, project_dirname, chat_number, model, effort) VALUES (?, ?, ?, ?, ?)"
                )
                conn.execute(sql, (*row, model, effort))

    def ensure_offered(self, agent_name: str, model: str, effort: str | None) -> None:
        """Refuse a model and an effort that a setting of agent *agent_name* cannot name.

        InvalidOperationError for a model that is not one of `list_models`, or an *effort* that is not one of its levels;
        None is the effort of a model that has none.
        """
        offered = next((m for m in self.list_models(agent_name) if m.name == model), None)
        if offered is None:
            raise InvalidOperationError(f"{agent_name} offers no model {model}")
        if effort not in offered.effort_choices():
            raise InvalidOperationError(f"{effort} is not an effort level of {model}")

    def run_agent(
        self,
        agent_name: str,
        message_key: MessageKey | SideMessageKey,
        cwd: Path,
        tmp_dir: Path,
        prompt: str,
        agent_session_id: str | None,
        model: str | None,
        effort: str | None,
        answer_token: str | None,
        spawned: Callable[[Kill, Send], None],
        on_step: Callable[[AgentStep], None],
    ) -> AgentRunResult:
        """Have agent *agent_name* write one answer to *prompt*, which may take long; a failed run is a result, not an error.

        The agent works in the folder *cwd* and may change its files. The commands it runs get the existing folder
        *tmp_dir* as their temp folder, in place of that of the system. *agent_session_id* resumes that session of the
        agent, so it remembers what it did there; None opens a new one. *model* is one of `list_models` and *effort*
        one of its levels; None leaves each to the CLI. With *answer_token* the agent can ask another agent and title the
        chat: `aiwe ask` and `aiwe title` in its shell reach the server of this app and name the answer by the token.
        None = it cannot, and neither can any agent of a Core with no `app_url`. *spawned* gets the kill of the run
        once the agent has started, and the way to send it the user's later messages: the answer then answers them
        too. *on_step* gets each finished piece of the agent's text and each call of a tool, as it happens, on the
        thread of the caller; and, with `done` false, what the agent is on meanwhile, which the next step replaces.
        The run of its CLI is recorded as a run of *message_key*, the answer it writes or the side message it answers:
        the command, the prompt, every line the CLI prints but the pieces of a block it prints whole later, and how it
        exited; not the later messages. While the CLI of the agent is being updated, the run fails at once and
        its CLI does not start. NotFoundError for a name no agent has.
        """
        agent = self.get_agent(agent_name)
        listener = self._record_run(message_key, prompt, spawned, on_step)
        env = {"TMPDIR": str(tmp_dir)}
        if answer_token is not None and self.core.app_url is not None:
            path = f"{self._bin_dir()}{os.pathsep}{os.environ.get('PATH', '')}"
            env |= {"AIWE_URL": self.core.app_url, "AIWE_TOKEN": answer_token, "PATH": path}
        cli = self._cli(agent.kind)
        with self._cli_use(cli) as allowed:
            if not allowed:
                error = f"{cli} is being updated: send the message again when it has finished"
                return AgentRunResult(text=None, error=error, agent_session_id=None)
            match agent.kind:
                case AgentKind.CLAUDE_CLI:
                    return claude_cli.run(agent, cwd, prompt, agent_session_id, model, effort, env, listener)
                case AgentKind.CODEX_CLI:
                    return codex_cli.run(agent, cwd, prompt, agent_session_id, model, effort, env, listener)

    def run_isolated_agent(
        self,
        agent_name: str,
        instructions: str,
        prompt: str,
        model: str,
        effort: str | None,
        mcp_server: McpServer,
        spawned: Callable[[Kill], None],
    ) -> AgentRunResult:
        """Have agent *agent_name* write one answer to *prompt* with the tools of *mcp_server* alone; a failed run is a result.

        The agent reaches no file and no command of the server, and no web. It follows *instructions* in place of those
        of its CLI, in a new session that is gone after the run. *model* and *effort* are as `ensure_offered` takes them. A
        model the CLI no longer offers fails the run. In place of such an effort the CLI takes another, and nothing tells.
        *spawned* gets the kill of the run once the agent has started. The run is not recorded: neither the prompt nor the
        answer is stored anywhere. While the CLI of the agent is being updated, the run fails at once. NotFoundError for a
        name no agent has.
        """
        agent = self.get_agent(agent_name)
        listener = AgentRunListener(
            started=lambda _argv, kill, _send: spawned(kill),
            event=lambda _line: None,
            step=lambda _step: None,
            exited=lambda _exit_code, _stderr: None,
        )
        cli = self._cli(agent.kind)
        with self._cli_use(cli) as allowed:
            if not allowed:
                error = f"{cli} is being updated: send the message again when it has finished"
                return AgentRunResult(text=None, error=error, agent_session_id=None)
            match agent.kind:
                case AgentKind.CLAUDE_CLI:
                    return claude_cli.run_isolated(agent, instructions, prompt, model, effort, mcp_server, listener)
                case AgentKind.CODEX_CLI:
                    return codex_cli.run_isolated(agent, instructions, prompt, model, effort, mcp_server, listener)

    def delete_side_chat_runs(self, side_chat_key: SideChatKey) -> None:
        """Delete the record of every run in the side chat, with its events. For the transaction that deletes the side chat."""
        with self.core.db.transaction() as conn:
            sql = (
                "DELETE FROM agent_events WHERE project_dirname = :project_dirname AND chat_number = :chat_number"
                " AND run_number IN (SELECT run_number FROM agent_runs WHERE project_dirname = :project_dirname"
                " AND chat_number = :chat_number AND side_chat_number = :side_chat_number)"
            )
            conn.execute(sql, asdict(side_chat_key))
            sql = "DELETE FROM agent_runs WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ?"
            conn.execute(sql, astuple(side_chat_key))

    @staticmethod
    def list_software() -> list[Software]:
        """Every package the app or its agents run, with the path of each of its commands, or None for a missing one."""
        return Software.find_all()

    @staticmethod
    def get_search_path() -> list[str]:
        """The folders the app and its agents look for a command in, in order: the `PATH` of the app's process."""
        return os.get_exec_path()

    def _bin_dir(self) -> Path:
        """The folder of the data dir that holds the commands of the app for the agents."""
        return self.core.data_dir / "bin"

    def _record_run(
        self,
        message_key: MessageKey | SideMessageKey,
        prompt: str,
        spawned: Callable[[Kill, Send], None],
        on_step: Callable[[AgentStep], None],
    ) -> AgentRunListener:
        """A listener that writes one run of *message_key* to `agent_runs` and `agent_events` as it goes.

        *message_key* is the answer the run writes, or the side message it answers. The kill and the steps pass on. The run
        gets the next number of the chat when the CLI has started.
        """
        chat_key = ChatKey(message_key.project_dirname, message_key.chat_number)
        run_number: int | None = None  # None until the CLI has started
        event_number = 0

        def now() -> str:
            # To the millisecond, so the gap between two rows can be measured.
            return datetime.now(UTC).isoformat(timespec="milliseconds")

        def started(argv: list[str], kill: Kill, send: Send) -> None:
            nonlocal run_number
            spawned(kill, send)
            with self.core.db.transaction() as conn:
                sql = (
                    "INSERT INTO agent_runs (project_dirname, chat_number, run_number,"
                    " message_number, side_chat_number, side_message_number, argv, prompt, started_at)"
                    " SELECT :project_dirname, :chat_number, coalesce(max(run_number), 0) + 1,"
                    " :message_number, :side_chat_number, :side_message_number, :argv, :prompt, :started_at FROM agent_runs"
                    " WHERE project_dirname = :project_dirname AND chat_number = :chat_number RETURNING run_number"
                )
                # A key fills its own columns; those of the other kind of key stay NULL.
                values = {"message_number": None, "side_chat_number": None, "side_message_number": None} | asdict(message_key)
                values |= {"argv": json.dumps(argv, ensure_ascii=False), "prompt": prompt, "started_at": now()}
                run_number = int(conn.execute(sql, values).fetchone()[0])

        def event(line: str) -> None:
            nonlocal event_number
            event_number += 1
            with self.core.db.transaction() as conn:
                sql = (
                    "INSERT INTO agent_events (project_dirname, chat_number, run_number, event_number, line, received_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)"
                )
                conn.execute(sql, (*astuple(chat_key), run_number, event_number, line, now()))

        def exited(exit_code: int, stderr: str) -> None:
            with self.core.db.transaction() as conn:
                sql = (
                    "UPDATE agent_runs SET stderr = ?, exit_code = ?, finished_at = ?"
                    " WHERE project_dirname = ? AND chat_number = ? AND run_number = ?"
                )
                conn.execute(sql, (stderr, exit_code, now(), *astuple(chat_key), run_number))

        return AgentRunListener(started=started, event=event, step=on_step, exited=exited)

    def _load_models(self, agent: Agent, forget: bool) -> Future[list[AgentModel]] | None:
        """Ask the agent's CLI for its models again, in a thread: a CLI takes seconds to answer.

        It returns at once, with what the CLI will give: its list, or the error. With *forget*, for a new login, the
        agent has no list until the CLI gives one. Otherwise its list stays until the new one comes, and when the CLI
        gives none. Of two loads of an agent only the later one stores its list. A CLI that gives no list also leaves
        the error of its thread in the output of the app. While the CLI is being updated nothing is asked, and None
        comes back: the update asks when it ends.
        """
        mark = object()
        with self._lock:
            if forget:
                self._models.pop(agent.name, None)
            self._model_loads[agent.name] = mark  # before the return below too: a list on its way may be of an old login
            if self._cli(agent.kind) in self._updating:
                return None
        match agent.kind:
            case AgentKind.CLAUDE_CLI:
                list_models = claude_cli.list_models
            case AgentKind.CODEX_CLI:
                list_models = codex_cli.list_models

        loaded: Future[list[AgentModel]] = Future()

        def load() -> None:
            try:
                models = list_models(agent)
            except Exception as e:
                loaded.set_exception(e)
                raise  # into the output of the app too
            with self._lock:
                if self._model_loads.get(agent.name) is mark:
                    self._models[agent.name] = models
            loaded.set_result(models)

        # A daemon: a CLI that hangs must not hold up the stop of the app.
        threading.Thread(target=load, name=f"models-{agent.name}", daemon=True).start()
        return loaded

    def _load_models_and_wait(self, agents: list[Agent]) -> list[ModelsReload]:
        """Ask the CLIs of *agents* for their models at once, each keeping its list meanwhile, and wait for every answer.

        It tells for each agent what changed. An agent whose CLI is being updated is left out: nothing was asked.
        """
        old = {agent.name: self.list_models(agent.name) for agent in agents}
        loads = [(agent.name, self._load_models(agent, forget=False)) for agent in agents]
        reloads = []
        for agent_name, loaded in loads:
            if loaded is None:
                continue
            error = loaded.exception()  # waits for the answer
            models = self.list_models(agent_name)
            old_names = {m.name for m in old[agent_name]}
            new_names = {m.name for m in models}
            added = [m for m in models if m.name not in old_names]
            removed = [m for m in old[agent_name] if m.name not in new_names]
            reloads.append(ModelsReload(agent_name, models, added, removed, None if error is None else str(error)))
        return reloads

    @contextmanager
    def _cli_use(self, cli: str) -> Iterator[bool]:
        """Count a run or a check of CLI *cli* while the block runs, so no update starts meanwhile.

        It gives False, and counts nothing, while the CLI is being updated: the block must not start it.
        """
        with self._lock:
            allowed = cli not in self._updating
            if allowed:
                self._cli_uses[cli] += 1
        try:
            yield allowed
        finally:
            if allowed:
                with self._lock:
                    self._cli_uses[cli] -= 1

    @staticmethod
    def _cli(kind: AgentKind) -> str:
        """The command of the CLI that agents of *kind* run: one update of it serves every agent of the kind."""
        match kind:
            case AgentKind.CLAUDE_CLI:
                return "claude"
            case AgentKind.CODEX_CLI:
                return "codex"

    def _validate_name(self, name: str) -> None:
        """Refuse a new agent name that is not lowercase letters, digits and dashes, or that an agent has."""
        if re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) is None:
            raise InvalidOperationError("an agent name is lowercase letters, digits and dashes")
        if self.core.db.conn.execute("SELECT 1 FROM agents WHERE name = ?", (name,)).fetchone() is not None:
            raise InvalidOperationError(f"the agent name {name} is taken")

    @staticmethod
    def _stored_options(kind: AgentKind, text: str) -> str:
        """The options *text* as `agents.options` holds them; InvalidOperationError for what an agent of *kind* cannot hold."""
        try:
            options = Agent.parse_options(text)
        except ValueError as e:
            raise InvalidOperationError(str(e)) from e
        match kind:
            case AgentKind.CLAUDE_CLI | AgentKind.CODEX_CLI:
                validate_cli_options(options)
        return "\n".join(f"{key}={value}" for key, value in options.items())
