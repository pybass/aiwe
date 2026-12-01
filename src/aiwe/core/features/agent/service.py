"""The agents: adding, changing and deleting one, listing them and their models, what each writes with, checking and running one.

Also the software the app and its agents need on the server.
"""

import json
import os
import shlex
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, override

from aiwe.core.db.models import Agent, AgentKind
from aiwe.core.errors import InvalidOperationError, NotFoundError
from aiwe.core.features.agent.adapters import claude_cli, codex_cli
from aiwe.core.features.agent.cli_process import validate_cli_settings
from aiwe.core.features.agent.contract import (
    AgentAnswer,
    AgentCheck,
    AgentModel,
    AgentRunListener,
    AgentStep,
    Kill,
    ModelSetting,
    Send,
)
from aiwe.core.features.agent.software import Software
from aiwe.core.service import Service

if TYPE_CHECKING:  # Core builds the services, so importing it for real here would close a cycle
    from aiwe.core.core import Core


class AgentService(Service):
    """Owner of `agents`, `agent_access` and `model_settings`, and the one place the kind of an agent becomes its adapter.

    It also holds, in memory, the models the CLI of each agent offers. It asks a CLI in the background at the start
    of the app and when an agent gets a login, and not again until a restart. `model_settings` holds which of them
    an agent writes with: in the app, in a project, in a chat.

    It writes the record of how the agents worked, `agent_runs` and `agent_events`.
    """

    def __init__(self, core: Core) -> None:
        super().__init__(core)
        self._models: dict[int, list[AgentModel]] = {}  # by agent id; no entry until the agent's CLI gave its list

    @override
    def on_start(self) -> None:
        """Write the `aiwe` command the agents run into `bin/` of the data dir, and ask every agent's CLI for its models."""
        # The `aiwe` an agent runs to ask another agent or to name the chat: this app, whatever else of that name is in
        # the PATH. In a folder of its own: the folder of this Python would also put its `python` before the agent's.
        command = self._bin_dir() / "aiwe"
        command.parent.mkdir(exist_ok=True)
        command.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m aiwe "$@"\n')
        command.chmod(0o700)
        for agent in self.list_agents():
            self._load_models(agent)

    def create_agent(self, kind: str, name: str, settings: str) -> Agent:
        """Add an agent, open to no user, and return it; the spaces around the name are dropped.

        The first agent of the app becomes its default agent. *settings* is what the kind takes, one per line as
        `key=value`. InvalidOperationError for an unknown kind, an empty name, a name another agent has, whatever the
        case of its letters, a line that is not a setting, a setting given twice, or a setting the kind cannot hold.
        """
        if kind not in AgentKind:
            raise InvalidOperationError(f"unknown agent kind {kind}")
        name = name.strip()
        stored_settings = self._stored_settings(AgentKind(kind), settings)
        with self.core.db.transaction() as conn:
            self._validate_name(name, None)
            sql = """
                INSERT INTO agents (kind, name, settings, is_default, created_at)
                VALUES (?, ?, ?, NOT EXISTS (SELECT 1 FROM agents), ?) RETURNING id
            """
            now = datetime.now(UTC).isoformat(timespec="seconds")
            agent_id = int(conn.execute(sql, (kind, name, stored_settings, now)).fetchone()[0])
        agent = self.get_agent(agent_id)
        self._load_models(agent)
        return agent

    def update_agent(self, agent_id: int, name: str, settings: str) -> None:
        """Set the name and the settings of the agent, by the rules of `create_agent`; its kind stays.

        *settings* takes the place of all the settings the agent has. NotFoundError for an id no agent has;
        InvalidOperationError for an empty name, a name another agent has, whatever the case of its letters, a line
        that is not a setting, a setting given twice, or a setting the kind cannot hold.
        """
        name = name.strip()
        with self.core.db.transaction() as conn:
            old = self.get_agent(agent_id)
            self._validate_name(name, agent_id)
            stored_settings = self._stored_settings(old.kind, settings)
            conn.execute("UPDATE agents SET name = ?, settings = ? WHERE id = ?", (name, stored_settings, agent_id))
        agent = self.get_agent(agent_id)
        if agent.settings != old.settings:  # another login may offer other models
            self._load_models(agent)

    def set_default_agent(self, agent_id: int) -> None:
        """Make the agent the default agent of the app, in place of the one that was; NotFoundError for an id no agent has."""
        with self.core.db.transaction() as conn:
            self.get_agent(agent_id)
            conn.execute("UPDATE agents SET is_default = (id = ?)", (agent_id,))

    def delete_agent(self, agent_id: int) -> None:
        """Delete the app's record of the agent; the folder and the login of its CLI stay on the server.

        NotFoundError for an id no agent has; InvalidOperationError for an agent with a message in a chat, and for
        the default agent of the app while it has another agent.
        """
        with self.core.db.transaction() as conn:
            # While the app has agents, one of them is the default.
            sql = "SELECT 1 FROM agents WHERE id = ? AND is_default AND (SELECT count(*) FROM agents) > 1"
            if conn.execute(sql, (agent_id,)).fetchone() is not None:
                raise InvalidOperationError("the default agent cannot be deleted: make another agent the default first")
            # Its messages name it, and the chat shows who wrote each one.
            if conn.execute("SELECT 1 FROM messages WHERE agent_id = ?", (agent_id,)).fetchone() is not None:
                raise InvalidOperationError("an agent that wrote in a chat cannot be deleted")
            if conn.execute("DELETE FROM agents WHERE id = ?", (agent_id,)).rowcount == 0:
                raise NotFoundError(f"agent {agent_id} not found")
        self._models.pop(agent_id, None)

    def list_agents(self) -> list[Agent]:
        """Every agent, by name."""
        rows = self.core.db.conn.execute("SELECT * FROM agents")
        # Sorted here: SQLite folds the case of ASCII letters only, and a name is any text.
        return sorted((Agent.from_row(row) for row in rows), key=lambda agent: (agent.name.casefold(), agent.id))

    def get_agent(self, agent_id: int) -> Agent:
        """Agent *agent_id*, with its settings; NotFoundError for an id no agent has."""
        row = self.core.db.conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"agent {agent_id} not found")
        return Agent.from_row(row)

    def find_agent(self, name: str) -> Agent | None:
        """The agent named *name*, without regard to the case of its letters and the spaces around it; None when no agent is."""
        name = name.strip().casefold()
        return next((agent for agent in self.list_agents() if agent.name.casefold() == name), None)

    def list_access(self, agent_id: int) -> dict[str, bool]:
        """Every user of the app, by username, with whether the agent is open to them. NotFoundError for an id no agent has."""
        self.get_agent(agent_id)
        sql = """
            SELECT username, agent_id IS NOT NULL AS is_open FROM users
            LEFT JOIN agent_access ON user_id = users.id AND agent_id = ?
            ORDER BY username
        """
        return {row["username"]: bool(row["is_open"]) for row in self.core.db.conn.execute(sql, (agent_id,))}

    def set_access(self, agent_id: int, username: str, allowed: bool) -> None:
        """Open the agent to user *username*, or close it when not *allowed*; a call that changes nothing is a no-op.

        An answer the agent writes for that user goes on. NotFoundError for an id no agent has, or an unknown user.
        """
        with self.core.db.transaction() as conn:
            self.get_agent(agent_id)
            row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if row is None:
                raise NotFoundError(f"user {username} not found")
            if allowed:
                conn.execute("INSERT OR IGNORE INTO agent_access (agent_id, user_id) VALUES (?, ?)", (agent_id, row["id"]))
            else:
                conn.execute("DELETE FROM agent_access WHERE agent_id = ? AND user_id = ?", (agent_id, row["id"]))

    def is_open(self, agent_id: int, user_id: int) -> bool:
        """Whether the agent is open to user *user_id*: whether that user may write to it."""
        sql = "SELECT 1 FROM agent_access WHERE agent_id = ? AND user_id = ?"
        return self.core.db.conn.execute(sql, (agent_id, user_id)).fetchone() is not None

    def list_open_agents(self, user_id: int) -> list[Agent]:
        """The agents open to user *user_id*, by name."""
        sql = "SELECT agent_id FROM agent_access WHERE user_id = ?"
        open_ids = {row["agent_id"] for row in self.core.db.conn.execute(sql, (user_id,))}
        return [agent for agent in self.list_agents() if agent.id in open_ids]

    def check_agent(self, agent_id: int) -> AgentCheck:
        """Check that the agent works, which may take a minute; a failed check is a result, not an error.

        The agent answers one short prompt, with its login and the settings its runs get: a real run, which spends
        a little of the account's limit. NotFoundError for an id no agent has.
        """
        agent = self.get_agent(agent_id)
        match agent.kind:
            case AgentKind.CLAUDE_CLI:
                return claude_cli.check(agent)
            case AgentKind.CODEX_CLI:
                return codex_cli.check(agent)

    def list_models(self, agent_id: int) -> list[AgentModel]:
        """The models the agent's CLI offers its login, as the CLI said when the app last asked it.

        Empty until the CLI answers, when it gave no list, and for an id no agent has.
        """
        return self._models.get(agent_id, [])

    def get_model_setting(self, agent_id: int, project_id: int | None = None, chat_id: int | None = None) -> ModelSetting:
        """What the agent writes with at one level: in chat *chat_id*, else in project *project_id*, else in the app.

        Name at most one of the two. The default of a chat is the setting of its project, then of the app, then the
        choice of the CLI; the default of a project starts at the app. A stored setting whose model or effort the CLI
        does not offer now is passed over, the level's own too. NotFoundError for an id no chat has.
        """
        levels: list[tuple[int | None, int | None]] = [(None, None)]  # `project_id` and `chat_id` of a row, from this level up
        if chat_id is not None:
            levels = [(None, chat_id), (self.core.services.chat.get_chat(chat_id).project_id, None), (None, None)]
        elif project_id is not None:
            levels = [(project_id, None), (None, None)]
        models = self.list_models(agent_id)
        offered = {(m.id, m_effort) for m in models for m_effort in m.effort_choices()}
        sql = "SELECT model, effort FROM model_settings WHERE agent_id = ? AND project_id IS ? AND chat_id IS ?"
        rows = [self.core.db.conn.execute(sql, (agent_id, *level)).fetchone() for level in levels]
        stored = [None if row is None else (row["model"], row["effort"]) for row in rows]
        own, *above = [setting if setting in offered else None for setting in stored]
        model, effort = own or (None, None)
        start = next((m for m in models if m.is_default), models[0] if models else None)
        cli_choice = (None, None) if start is None else (start.id, start.start_effort())
        default_model, default_effort = next((setting for setting in above if setting is not None), cli_choice)
        return ModelSetting(models, model, effort, default_model, default_effort)

    def get_new_chat_model_setting(self, agent_id: int, project_id: int) -> ModelSetting:
        """What the agent writes with in a chat of the project that is not made yet.

        Such a chat sets nothing itself, and its default is what the project gives: the setting of the project, else
        of the app, else the choice of the CLI.
        """
        setting = self.get_model_setting(agent_id, project_id=project_id)
        return ModelSetting(setting.models, None, None, *setting.used())

    def set_model_setting(
        self, agent_id: int, project_id: int | None, chat_id: int | None, model: str | None, effort: str | None
    ) -> None:
        """Set what the agent writes with at one level: in chat *chat_id*, else in project *project_id*, else in the app.

        Name at most one of the two. *model* is one of `list_models`, and *effort* one of its levels, or None for a
        model that has none. None for *model* takes the setting of the level away, and *effort* is not used: the agent
        writes there with the default again. NotFoundError for an id no agent has; InvalidOperationError for a model
        the agent's CLI does not offer, or an effort that is not a level of the model.
        """
        agent = self.get_agent(agent_id)
        if model is not None:
            offered = next((m for m in self.list_models(agent_id) if m.id == model), None)
            if offered is None:
                raise InvalidOperationError(f"{agent.name} offers no model {model}")
            if effort not in offered.effort_choices():
                raise InvalidOperationError(f"{effort} is not an effort level of {model}")
        level = (agent_id, project_id, chat_id)
        with self.core.db.transaction() as conn:
            conn.execute("DELETE FROM model_settings WHERE agent_id = ? AND project_id IS ? AND chat_id IS ?", level)
            if model is not None:
                sql = "INSERT INTO model_settings (agent_id, project_id, chat_id, model, effort) VALUES (?, ?, ?, ?, ?)"
                conn.execute(sql, (*level, model, effort))

    def run_agent(
        self,
        agent_id: int,
        message_id: int,
        cwd: Path,
        tmp_dir: Path,
        prompt: str,
        session_id: str | None,
        model: str | None,
        effort: str | None,
        ask_token: str | None,
        spawned: Callable[[Kill, Send], None],
        on_step: Callable[[AgentStep], None],
    ) -> AgentAnswer:
        """Have the agent write one answer to *prompt*, which may take long; a failed run is an answer, not an error.

        The agent works in the folder *cwd* and may change its files. The commands it runs get the existing folder
        *tmp_dir* as their temp folder, in place of that of the system. *session_id* resumes that session of its CLI,
        so the agent remembers what it did there; None opens a new one. *model* is one of `list_models` and *effort*
        one of its levels; None leaves each to the CLI. With *ask_token* the agent can ask another agent and name the
        chat: `aiwe ask` and `aiwe title` in its shell reach the server of this app and name the answer by the token.
        None = it cannot, and neither can any agent of a Core with no `app_url`. *spawned* gets the kill of the run
        once the agent has started, and the way to send it the user's later messages: the answer then answers them
        too. *on_step* gets each finished piece of the agent's text and each call of a tool, as it happens, on the
        thread of the caller; and, with `done` false, what the agent is on meanwhile, which the next step replaces.
        The run of its CLI is recorded as a run of *message_id*, the answer it writes: the command, the prompt, every
        line the CLI prints but the pieces of a block it prints whole later, and how it exited; not the later
        messages. NotFoundError for an id no agent has.
        """
        agent = self.get_agent(agent_id)
        listener = self._record_run(message_id, prompt, spawned, on_step)
        env = {"TMPDIR": str(tmp_dir)}
        if ask_token is not None and self.core.app_url is not None:
            path = f"{self._bin_dir()}{os.pathsep}{os.environ.get('PATH', '')}"
            env |= {"AIWE_URL": self.core.app_url, "AIWE_TOKEN": ask_token, "PATH": path}
        match agent.kind:
            case AgentKind.CLAUDE_CLI:
                return claude_cli.run(agent, cwd, prompt, session_id, model, effort, env, listener)
            case AgentKind.CODEX_CLI:
                return codex_cli.run(agent, cwd, prompt, session_id, model, effort, env, listener)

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
        self, message_id: int, prompt: str, spawned: Callable[[Kill, Send], None], on_step: Callable[[AgentStep], None]
    ) -> AgentRunListener:
        """A listener that writes one agent run to `agent_runs` and `agent_events` as it goes; the kill and the steps pass on."""
        agent_run_id: int | None = None  # None until the CLI has started
        seq = 0

        def now() -> str:
            # To the millisecond, so the gap between two rows can be measured.
            return datetime.now(UTC).isoformat(timespec="milliseconds")

        def started(argv: list[str], kill: Kill, send: Send) -> None:
            nonlocal agent_run_id
            spawned(kill, send)
            with self.core.db.transaction() as conn:
                sql = "INSERT INTO agent_runs (message_id, argv, prompt, started_at) VALUES (?, ?, ?, ?) RETURNING id"
                values = (message_id, json.dumps(argv, ensure_ascii=False), prompt, now())
                agent_run_id = int(conn.execute(sql, values).fetchone()[0])

        def event(line: str) -> None:
            nonlocal seq
            seq += 1
            with self.core.db.transaction() as conn:
                sql = "INSERT INTO agent_events (agent_run_id, seq, line, received_at) VALUES (?, ?, ?, ?)"
                conn.execute(sql, (agent_run_id, seq, line, now()))

        def exited(exit_code: int, stderr: str) -> None:
            with self.core.db.transaction() as conn:
                sql = "UPDATE agent_runs SET stderr = ?, exit_code = ?, finished_at = ? WHERE id = ?"
                conn.execute(sql, (stderr, exit_code, now(), agent_run_id))

        return AgentRunListener(started=started, event=event, step=on_step, exited=exited)

    def _load_models(self, agent: Agent) -> None:
        """Forget the models of the agent and ask its CLI for them again, in a thread: a CLI takes seconds to answer.

        A CLI that gives no list leaves the agent without one, and the error of its thread in the output of the app.
        """
        self._models.pop(agent.id, None)
        match agent.kind:
            case AgentKind.CLAUDE_CLI:
                list_models = claude_cli.list_models
            case AgentKind.CODEX_CLI:
                list_models = codex_cli.list_models

        def load() -> None:
            self._models[agent.id] = list_models(agent)

        # A daemon: a CLI that hangs must not hold up the stop of the app.
        threading.Thread(target=load, name=f"models-{agent.id}", daemon=True).start()

    def _validate_name(self, name: str, agent_id: int | None) -> None:
        """Refuse an empty name, and the name of another agent than *agent_id*, whatever the case of its letters."""
        if not name:
            raise InvalidOperationError("the agent name is empty")
        # Compared here: SQLite folds the case of ASCII letters only, and a name is any text.
        if any(agent.name.casefold() == name.casefold() and agent.id != agent_id for agent in self.list_agents()):
            raise InvalidOperationError(f"the agent name {name} is taken")

    @staticmethod
    def _stored_settings(kind: AgentKind, text: str) -> str:
        """The settings *text* as `agents.settings` holds them; InvalidOperationError for what an agent of *kind* cannot hold."""
        try:
            settings = Agent.parse_settings(text)
        except ValueError as e:
            raise InvalidOperationError(str(e)) from e
        match kind:
            case AgentKind.CLAUDE_CLI | AgentKind.CODEX_CLI:
                validate_cli_settings(settings)
        return "\n".join(f"{key}={value}" for key, value in settings.items())
