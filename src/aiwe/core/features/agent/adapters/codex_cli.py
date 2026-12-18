"""The `codex` CLI as an agent: the check of its login, its update, its models, and one run of its app server per answer.

A run works in a project folder, with every permission, or is isolated: with the tools of one MCP server and nothing else.
"""

import contextlib
import json
import shlex
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Mapping
from importlib.metadata import version
from pathlib import Path
from typing import Any

from aiwe.core.db.models import Agent
from aiwe.core.features.agent.cli_process import CHECK_PROMPT, CliInput, check_cli, cli_env, run_cli, update_cli
from aiwe.core.features.agent.contract import (
    AgentCheck,
    AgentModel,
    AgentRunListener,
    AgentRunResult,
    AgentStep,
    CliUpdate,
    McpServer,
)

_HOME_VARIABLE = "CODEX_HOME"
# The first request to an app server. The notifications it turns off carry a text or the output of a command piece by
# piece; each whole text comes again when its item is completed. `item/agentMessage/delta` stays on: the pieces of the
# text the agent writes.
_INITIALIZE: dict[str, object] = {
    "clientInfo": {"name": "aiwe", "version": version("aiwe")},
    "capabilities": {
        "optOutNotificationMethods": [
            "item/plan/delta",
            "item/reasoning/summaryTextDelta",
            "item/reasoning/summaryPartAdded",
            "item/reasoning/textDelta",
            "item/commandExecution/outputDelta",
            "item/fileChange/outputDelta",
            "item/fileChange/patchUpdated",
            "item/mcpToolCall/progress",
        ]
    },
}
# The same for an isolated run: `environments` of a thread and of a turn is an experimental field.
_INITIALIZE_ISOLATED = _INITIALIZE | {"capabilities": {"experimentalApi": True}}
_INITIALIZED = json.dumps({"method": "initialized"})  # the notification a client sends after `_INITIALIZE`
# Holds the token of the MCP server of an isolated run. The CLI puts it into the header itself.
_TOKEN_VARIABLE = "AIWE_MCP_TOKEN"  # noqa: S105 -- the name of a variable, not a token
# What an isolated run turns off, only as a second protection: with no environment in its thread the agent reaches no
# file and no command anyway. A new version of the CLI may bring a tool that is missing here. `code_mode_host` stays on:
# the agent calls the tools of the MCP server through it.
_SERVER_FEATURES = [
    "shell_tool",
    "unified_exec",
    "apps",
    "plugins",
    "hooks",
    "browser_use",
    "computer_use",
    "image_generation",
    "in_app_browser",
    "multi_agent",
    "view_image",
    "goals",
    "memories",
    "tool_suggest",
]


def check(agent: Agent) -> AgentCheck:
    """Answer one short prompt with the agent's login: a real run, which spends a little of the account's limit."""
    # The run is in a temporary folder, and codex refuses a folder outside a git repository without the flag.
    return check_cli(agent, _HOME_VARIABLE, ["codex", "exec", "--skip-git-repo-check", "--ephemeral", CHECK_PROMPT])


def update() -> CliUpdate:
    """Update the CLI by its own command, which runs the install script again, or Homebrew for an install by Homebrew."""
    return update_cli(["codex", "update"])


def list_models(agent: Agent) -> list[AgentModel]:
    """The models the CLI offers the agent's login, from `model/list` of its app server; the hidden ones are left out.

    No model is called, so it spends nothing of the account's limit. RuntimeError when the CLI is missing, gives no
    list, or does not answer in a minute.
    """
    binary = shutil.which("codex")
    if binary is None:
        raise RuntimeError("codex is not in the PATH of the app")
    env = cli_env(agent, _HOME_VARIABLE)
    listed: list[Any] = []
    with (
        tempfile.TemporaryDirectory() as cwd,
        tempfile.TemporaryFile("w+") as errors,
        subprocess.Popen(  # noqa: S603 -- fixed argv, resolved binary, no shell
            [binary, "app-server"], cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True
        ) as proc,
    ):
        if proc.stdin is None or proc.stdout is None:
            raise RuntimeError("Popen gave no pipes")
        timer = threading.Timer(60, proc.kill)  # the read below then ends
        timer.start()
        try:
            request_id = 2
            proc.stdin.write(f"{_request(1, 'initialize', _INITIALIZE)}\n{_INITIALIZED}\n{_request(2, 'model/list', {})}\n")
            proc.stdin.flush()
            for line in proc.stdout:
                match json.loads(line):
                    case {"id": int(answered), "result": {"data": list(page), **rest}} if answered == request_id:
                        listed += page
                        if rest.get("nextCursor") is None:
                            break
                        request_id += 1
                        proc.stdin.write(_request(request_id, "model/list", {"cursor": rest["nextCursor"]}) + "\n")
                        proc.stdin.flush()
                    case {"id": int(answered), "error": error} if answered == request_id:
                        raise RuntimeError(f"codex gave no model list: {error}")
                    case _:
                        pass
            else:
                errors.seek(0)
                raise RuntimeError(f"codex gave no model list: {errors.read().strip()}")
        finally:
            timer.cancel()
    return [
        AgentModel(
            name=m["model"],
            title=m["displayName"],
            efforts=[level["reasoningEffort"] for level in m["supportedReasoningEfforts"]],
            is_default=m["isDefault"],
            default_effort=m["defaultReasoningEffort"],
        )
        for m in listed
        if not m["hidden"]
    ]


def run(
    agent: Agent,
    cwd: Path,
    prompt: str,
    agent_session_id: str | None,
    model: str | None,
    effort: str | None,
    env: dict[str, str],
    listener: AgentRunListener,
) -> AgentRunResult:
    """Write one answer to *prompt* in the folder *cwd*, whose files the CLI may change without asking.

    *agent_session_id* resumes that thread of the CLI; None opens a new one. *model* and *effort* come from `list_models`,
    and a resumed thread may change both. None leaves each to the CLI: a resumed thread then stays on the model and
    the effort it last ran on. The CLI runs with the agent's login, with no sandbox, and with the settings of its home:
    those of the server's account when the agent has no home of its own. It reads `AGENTS.md` of *cwd* itself, anew at
    every run. *env* is added to its environment. *listener* hears the start of the CLI, the lines of its output as
    they come with the step read out of each, and its exit; it hears nothing when the CLI is missing. At the start it
    also gets the way to send the user's
    later messages. A message that comes after the last step of the agent gets a turn of its own in the same run.
    A run that failed is a result with `error`, a killed one included; it names its session once the CLI has named it.
    A run fails when one of its turns fails, even if a later one ends well; its text is then of the turns that did.
    """
    env = cli_env(agent, _HOME_VARIABLE) | env
    argv = ["codex", "app-server"]
    return run_cli(
        argv, cwd, env, listener, lambda cli_input: _Talk(cli_input, cwd, prompt, agent_session_id, model, effort, None)
    )


def run_isolated(
    agent: Agent,
    instructions: str,
    prompt: str,
    model: str,
    effort: str | None,
    mcp_server: McpServer,
    listener: AgentRunListener,
) -> AgentRunResult:
    """Write one answer to *prompt* with the tools of *mcp_server* alone: no files, no commands, no web.

    *instructions* take the place of the CLI's own. *model* and *effort* come from `list_models`; None for a model with no
    levels. The CLI runs in an empty folder, with a home folder of its own that holds only the login of the agent: the
    settings, rules and MCP servers of the agent's usual home stay out. Both are gone after the run, with the logs the
    CLI keeps of the talk. An agent whose login is not in the file `auth.json` of its usual home, but in a keyring, fails.
    *listener* and a failed run are as in `run`.
    """
    env = cli_env(agent, _HOME_VARIABLE)
    login = Path(env.get(_HOME_VARIABLE) or Path.home() / ".codex") / "auth.json"
    if not login.is_file():
        error = "codex keeps the login of this agent in no `auth.json` file, and an isolated agent needs one"
        return AgentRunResult(text=None, error=error, agent_session_id=None)
    argv = ["codex", "app-server"]
    for feature in _SERVER_FEATURES:
        argv += ["--disable", feature]
    server = f'url={json.dumps(mcp_server.url)},bearer_token_env_var="{_TOKEN_VARIABLE}"'
    for setting in (
        'web_search="disabled"',
        "project_doc_max_bytes=0",
        "skills.include_instructions=false",
        "agents.enabled=false",
        # Without the approval every call of a tool is refused: nobody is there to allow it.
        f'mcp_servers.{mcp_server.name}={{{server},default_tools_approval_mode="approve",required=true}}',
    ):
        argv += ["-c", setting]
    with tempfile.TemporaryDirectory() as folder:
        home, cwd = Path(folder) / "home", Path(folder) / "work"
        home.mkdir()
        cwd.mkdir()
        # A link, not a copy: the CLI renews a login by writing through it, and a copy would keep the new one from the agent.
        (home / "auth.json").symlink_to(login)
        env |= {_HOME_VARIABLE: str(home), _TOKEN_VARIABLE: mcp_server.token}
        return run_cli(
            argv, cwd, env, listener, lambda cli_input: _Talk(cli_input, cwd, prompt, None, model, effort, instructions)
        )


def _request(request_id: int, method: str, params: Mapping[str, object]) -> str:
    """One request to the app server, as the line it reads."""
    return json.dumps({"id": request_id, "method": method, "params": params})


class _Talk:
    """The talk with the app server in one run: it opens the thread, starts a turn on each text, and reads the answers.

    `send` is called from any thread. Everything else runs on the thread that reads the output of the server.
    """

    def __init__(
        self,
        cli_input: CliInput,
        cwd: Path,
        prompt: str,
        agent_session_id: str | None,
        model: str | None,
        effort: str | None,
        isolated_instructions: str | None,
    ) -> None:
        """*isolated_instructions* make the run an isolated one, with them as its instructions; None = a run in a project."""
        self.session: str | None = None  # the thread the run is in, once the server has named it
        self.session_lost = False  # the server no longer has the thread it was asked to resume
        self.texts: list[str] = []  # the answer of every turn that ended well
        self.error: str | None = None  # why the run failed; None while every turn ended well
        self.over = False  # the input is closed: the last turn ended, or the thread did not open
        self._input = cli_input
        self._cwd = cwd
        self._resumed = agent_session_id  # the thread the run was asked to resume; None = a new one
        # What every turn is asked for with, beside its input.
        self._turn_options: dict[str, object] = {
            key: value for key, value in (("model", model), ("effort", effort)) if value is not None
        }
        self._lock = threading.Lock()  # guards `over` and the fields below
        self._waiting = [prompt]  # the texts no turn has got yet, in the order they came
        self._starting = True  # the thread or a turn is asked for, and the server has not answered yet
        self._turn_request = 0  # the id of the last request for a turn
        self._turn_id: str | None = None  # the turn that runs
        # The texts sent into the running turn that the server has not answered for yet, by the id of the request.
        self._steers: dict[int, str] = {}
        self._last_request = 2
        self._answers: list[str] = []  # the texts of the running turn that the server marked as parts of its answer
        self._last_text: str | None = None  # the last text of the running turn: its answer when the server marked none
        self._text = ""  # the text the agent writes now, as far as it has come
        # No question in any run: nobody is there to answer it.
        thread: dict[str, object] = {"cwd": str(cwd), "approvalPolicy": "never"}
        if isolated_instructions is None:
            # A headless CLI cannot ask for a permission, so it gets them all.
            thread["sandbox"] = "danger-full-access"
        else:
            # With no environment the agent has no place where a command runs or a file is read.
            thread |= {"sandbox": "read-only", "environments": [], "ephemeral": True, "baseInstructions": isolated_instructions}
            self._turn_options["environments"] = []
        cli_input.write(_request(1, "initialize", _INITIALIZE if isolated_instructions is None else _INITIALIZE_ISOLATED))
        cli_input.write(_INITIALIZED)
        if agent_session_id is None:
            cli_input.write(_request(2, "thread/start", thread))
        else:
            cli_input.write(_request(2, "thread/resume", {"threadId": agent_session_id, "excludeTurns": True, **thread}))

    def send(self, text: str) -> bool:
        """Give the agent one more message of the user and return at once; False once the talk is over."""
        with self._lock:
            if self.over:
                return False
            if self._turn_id is None:
                self._waiting.append(text)
                return True
            return self._steer(text)

    @staticmethod
    def is_partial(line: str) -> bool:
        """Whether *line* of the server's output holds only a piece of a text; the text comes whole in a later line."""
        # By its first key, without parsing: a line the server starts otherwise is only taken for a whole one.
        return line.startswith('{"method":"item/agentMessage/delta"')

    def read(self, line: str) -> list[AgentStep]:
        """Take one line of the server's output, go on with the talk as it says, and return the step of the agent in it."""
        step: AgentStep | None = None
        with self._lock:
            match json.loads(line):
                # The server asks its client, such as for an answer of the user: unanswered, the turn would wait forever.
                case {"id": request_id, "method": str(method)}:
                    error = {"code": -32601, "message": f"aiwe answers no {method}"}
                    self._input.write(json.dumps({"id": request_id, "error": error}))
                case {"id": 2, "result": {"thread": {"id": str(thread_id)}}}:
                    self.session = thread_id
                    self._starting = False
                case {"id": 2, "error": {"message": str(reason)}}:
                    self.session_lost = self._resumed is not None and "no rollout found" in reason
                    self._fail(reason)
                case {"id": int(request_id), "result": {"turn": {"id": str(turn_id)}}} if request_id == self._turn_request:
                    self._turn_id = turn_id
                    self._starting = False
                    for text in self._waiting:  # they came while the turn had no id
                        self._steer(text)
                    self._waiting = []
                case {"id": int(request_id), "error": {"message": str(reason)}} if request_id == self._turn_request:
                    self._fail(reason)
                case {"id": int(request_id), "result": _} if request_id in self._steers:
                    del self._steers[request_id]
                # The turn ended before the server took the text: it gets a turn of its own.
                case {"id": int(request_id), "error": _} if request_id in self._steers:
                    self._waiting.append(self._steers.pop(request_id))
                # The lines of a subagent name a thread of its own, and none of them is read here.
                case {"method": "turn/completed", "params": {"threadId": self.session, "turn": dict(turn)}}:
                    answer = "\n\n".join(self._answers) or self._last_text
                    match turn:
                        case {"status": "completed"} if answer:
                            self.texts.append(answer)
                        case {"status": "completed"}:
                            self.error = "codex ended a turn with no answer"
                        case {"error": {"message": str(reason)}}:
                            self.error = f"codex failed: {reason}"
                        case _:
                            self.error = f"codex failed: the turn is {turn.get('status')}"
                    self._turn_id, self._answers, self._last_text = None, [], None
                case {"method": "item/started", "params": {"threadId": self.session, "item": {"type": "agentMessage"}}}:
                    self._text = ""
                case {"method": "item/agentMessage/delta", "params": {"threadId": self.session, "delta": str(delta)}}:
                    self._text += delta
                    step = AgentStep(tool=None, text=self._text, done=False)
                case {"method": "item/started", "params": {"threadId": self.session, "item": dict(item)}}:
                    step = _started_step(item, self._cwd)
                case {"method": "item/completed", "params": {"threadId": self.session, "item": dict(item)}}:
                    step = self._completed_step(item)
                case _:
                    pass
            if not self.over and not self._starting and self._turn_id is None and not self._steers:
                self._go_on()
        return [] if step is None else [step]

    def result(self, exit_code: int, stderr: str) -> AgentRunResult:
        """What the run gave, asked once the server is gone."""
        if self.session_lost:
            lost = f"codex lost the session {self._resumed}"
            return AgentRunResult(text=None, error=lost, agent_session_id=None, agent_session_lost=True)
        error = self.error
        # The talk did not get to its end: the run was killed or broke. Its thread holds the work so far, for the
        # agent's next run to resume. A killed app server exits with 0.
        if error is None and not (self.over and exit_code == 0):
            error = f"codex exited with {exit_code}: {stderr.strip()}"
        return AgentRunResult(text="\n\n".join(self.texts) if self.texts else None, error=error, agent_session_id=self.session)

    def _completed_step(self, item: dict[str, object]) -> AgentStep | None:
        """The step in an item of the thread that is completed; a text of the agent is also kept for the answer of the turn."""
        match item:
            case {"type": "agentMessage", "text": str(text)} if text.strip():
                # A text before a tool call is a note on the work, and the server marks the parts of the answer. With
                # a model that marks nothing, the last text is the answer.
                if item.get("phase") in ("partial_answer", "final_answer"):
                    self._answers.append(text.strip())
                self._last_text = text.strip()
                return AgentStep(tool=None, text=text.strip())
            case {"type": "webSearch", "query": str(query)}:
                return AgentStep(tool="web search", text=query)
            case _:
                return None

    def _go_on(self) -> None:
        """Start a turn on the texts that wait, or end the talk when none does. The lock is held, and no turn runs."""
        if not self._waiting:
            # With its input open the server would wait for a request forever; with it closed, it exits.
            self.over = True
            self._input.close()
            return
        self._starting = True
        self._last_request += 1
        self._turn_request = self._last_request
        texts = [{"type": "text", "text": text} for text in self._waiting]
        turn = {"threadId": self.session, "input": texts, **self._turn_options}
        self._waiting = []
        self._input.write(_request(self._turn_request, "turn/start", turn))

    def _steer(self, text: str) -> bool:
        """Send *text* into the running turn; False when the input of the CLI is closed. The lock is held."""
        self._last_request += 1
        self._steers[self._last_request] = text
        steer = {"threadId": self.session, "expectedTurnId": self._turn_id, "input": [{"type": "text", "text": text}]}
        return self._input.write(_request(self._last_request, "turn/steer", steer))

    def _fail(self, reason: str) -> None:
        """End the talk as failed for *reason*. The lock is held."""
        self.error = f"codex failed: {reason}"
        self.over = True
        self._input.close()


def _started_step(item: dict[str, object], cwd: Path) -> AgentStep | None:
    """The tool call in an item of the thread that has just started; most items hold none."""
    match item:
        case {"type": "commandExecution", "command": str(command)}:
            # The command comes inside a call of the shell: `/bin/zsh -lc '<command>'`.
            with contextlib.suppress(ValueError):
                parts = shlex.split(command)
                if len(parts) == 3 and parts[1] == "-lc":
                    command = parts[2]
            return AgentStep(tool="command", text=command.strip().partition("\n")[0].removeprefix(f"{cwd}/"))
        case {"type": "fileChange", "changes": list(changes)}:
            paths = [str(change["path"]).removeprefix(f"{cwd}/") for change in changes if isinstance(change, dict)]
            return AgentStep(tool="file change", text=", ".join(paths))
        case {"type": "mcpToolCall", "server": str(server), "tool": str(tool)}:
            return AgentStep(tool=f"{server}.{tool}", text="")
        case _:
            return None
