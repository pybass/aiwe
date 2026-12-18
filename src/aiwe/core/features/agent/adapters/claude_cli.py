"""The `claude` CLI as an agent: the check of its login, its update, its list of models, and one print-mode run per answer.

A run works in a project folder, with every permission, or is isolated: with the tools of one MCP server and nothing else.
"""

import contextlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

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

_HOME_VARIABLE = "CLAUDE_CONFIG_DIR"
# No settings of the server's account: its hooks, plugins and MCP servers would run too. The login is not a setting.
_NO_USER_SETTINGS = ["--setting-sources", "", "--strict-mcp-config"]
# JSON lines both ways. In: the input stays open for the user's later messages. Out: one line per step, as it happens;
# print mode gives that only with `--verbose`. Partial messages: each block of the agent also comes piece by piece while
# it is written, before the line that holds it whole.
_STREAM = ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
# Holds the token of the MCP server of an isolated run. The CLI puts it into the header itself.
_TOKEN_VARIABLE = "AIWE_MCP_TOKEN"  # noqa: S105 -- the name of a variable, not a token


def check(agent: Agent) -> AgentCheck:
    """Answer one short prompt with the agent's login: a real run, which spends a little of the account's limit."""
    return check_cli(agent, _HOME_VARIABLE, ["claude", "-p", CHECK_PROMPT, "--no-session-persistence", *_NO_USER_SETTINGS])


def update() -> CliUpdate:
    """Update the CLI by its own command; an install by a package manager tells to update there and changes nothing."""
    return update_cli(["claude", "update"])


def list_models(agent: Agent) -> list[AgentModel]:
    """The models the CLI offers the agent's login, from its answer to the `initialize` control request.

    Each goes by the exact name the CLI resolves it to, such as `claude-opus-5-5`, never by an alias. No model is
    called, so it spends nothing of the account's limit. RuntimeError when the CLI is missing or gives no list;
    subprocess.TimeoutExpired when it does not answer in a minute.
    """
    binary = shutil.which("claude")
    if binary is None:
        raise RuntimeError("claude is not in the PATH of the app")
    argv = [binary, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    argv += ["--no-session-persistence", *_NO_USER_SETTINGS]
    request = {"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}}
    env = cli_env(agent, _HOME_VARIABLE)
    with tempfile.TemporaryDirectory() as cwd:
        # The CLI answers the request and exits once stdin closes with no prompt.
        proc = subprocess.run(  # noqa: S603 -- fixed argv, resolved binary, no shell
            argv, input=json.dumps(request) + "\n", capture_output=True, text=True, env=env, cwd=cwd, timeout=60, check=False
        )
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    response = next((event["response"] for event in events if event.get("type") == "control_response"), None)
    if response is None or response.get("subtype") != "success":
        raise RuntimeError(f"claude gave no model list: {proc.stderr.strip() or proc.stdout[-2000:]}")
    listed = response["response"]["models"]
    # The CLI lists some models by an alias it moves to a newer model, such as `opus`. A setting must stay on the
    # model the user picked, and a message names the model it was written with, so each goes by its resolved name.
    # `default` is an alias for a model the list holds anyway: it is left out, and that model is marked instead.
    resolved = next((m.get("resolvedModel") for m in listed if m["value"] == "default"), None)
    return [
        AgentModel(
            name=m.get("resolvedModel") or m["value"],
            title=m["displayName"],
            efforts=m.get("supportedEffortLevels") or [],
            is_default=resolved is not None and m.get("resolvedModel") == resolved,
            default_effort=None,  # the CLI names none
        )
        for m in listed
        if m["value"] != "default"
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

    *agent_session_id* resumes that session of the CLI; None opens a new one. *model* and *effort* come from `list_models`,
    and a resumed session may change both. None leaves each to the CLI: a resumed session then stays on the model it
    last ran on, at that model's default effort. The CLI runs with the agent's login and none of the settings of the
    server's account; `AGENTS.md` of *cwd* joins its system prompt. *env* is added to its environment. A command of
    the agent may run for up to a day when the agent asks for that. *listener* hears the start of the CLI, the lines
    of its output as they come with the steps read out of them, and its exit; it hears nothing when the CLI is missing.
    At the start it also gets the way to send the user's later messages. It works until the CLI has given an answer
    and no command it started in the background runs.
    A run that failed is a result with `error`, a killed one included; it names its session once the CLI has named it.
    A run fails when one of its turns fails, even if a later one ends well; its text is then of the turns that did.
    """
    argv = _run_argv(cwd, agent_session_id, model, effort)
    # The CLI lets a command run for 10 minutes at most, and `aiwe ask` waits for another agent for longer. The
    # default stays, 2 minutes: only a command the agent gives a longer time gets it.
    env = cli_env(agent, _HOME_VARIABLE) | env | {"BASH_MAX_TIMEOUT_MS": "86400000"}
    return run_cli(argv, cwd, env, listener, lambda cli_input: _Talk(cli_input, cwd, prompt, agent_session_id, None))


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

    *instructions* take the place of the CLI's own system prompt. *model* and *effort* come from `list_models`; None for a
    model with no levels. The CLI runs in an empty folder that is gone after the run, and keeps no session, so the
    result names one that nothing can resume. A run whose CLI did not connect to *mcp_server* fails. *listener* and a
    failed run are as in `run`.
    """
    server = {"type": "http", "url": mcp_server.url, "headers": {"Authorization": f"Bearer ${{{_TOKEN_VARIABLE}}}"}}
    with tempfile.TemporaryDirectory() as folder:
        # In a file: every user of the server may read a command line.
        instructions_path = Path(folder) / "instructions.md"
        instructions_path.write_text(instructions)
        argv = ["claude", *_STREAM, "--no-session-persistence", *_NO_USER_SETTINGS]
        argv += ["--tools", "", "--disable-slash-commands", "--restricted"]
        argv += ["--mcp-config", json.dumps({"mcpServers": {mcp_server.name: server}})]
        argv += ["--allowedTools", f"mcp__{mcp_server.name}", "--system-prompt-file", str(instructions_path), "--model", model]
        if effort is not None:
            argv += ["--effort", effort]
        # With no tool at all the CLI still puts a file the prompt names as `@/path` into the prompt. The variable turns
        # that off. `--restricted` is the second protection: it keeps the CLI to the files of its empty folder.
        env = cli_env(agent, _HOME_VARIABLE) | {"CLAUDE_CODE_DISABLE_ATTACHMENTS": "1", _TOKEN_VARIABLE: mcp_server.token}
        return run_cli(
            argv, Path(folder), env, listener, lambda cli_input: _Talk(cli_input, Path(folder), prompt, None, mcp_server.name)
        )


class _Talk:
    """The talk with the CLI in one run: it gives the prompt, reads the stream, and closes the input once the answer is given.

    `send` is called from any thread. Everything else runs on the thread that reads the output of the CLI.
    """

    def __init__(
        self, cli_input: CliInput, cwd: Path, prompt: str, agent_session_id: str | None, mcp_server_name: str | None
    ) -> None:
        """*mcp_server_name* is the MCP server the run cannot do without; None = it needs none."""
        self._input = cli_input
        self._cwd = cwd
        self._resumed = agent_session_id  # the session the run was asked to resume; None = a new one
        self._mcp_server_name = mcp_server_name
        self._session: str | None = None  # the session the CLI runs in: every line of its stream names it
        # A message sent too late for the agent's next step gets a turn of its own, which ends with its own result.
        self._texts: list[str] = []  # the text of every turn that ended well
        self._error: str | None = None  # why the run failed; None while every turn ended well
        self._background = False  # a command the agent left running in the background still runs
        self._ended = False  # the last line was a result: a run that got to its end closes the stream with one
        self._text = ""  # the text the agent writes now, as far as it has come
        cli_input.write(_message(prompt))

    def send(self, text: str) -> bool:
        """Give the agent one more message of the user and return at once; False once the input of the CLI is closed."""
        return self._input.write(_message(text))

    @staticmethod
    def is_partial(line: str) -> bool:
        """Whether *line* of the CLI's stream holds only a piece of a block; the block comes whole in a later line."""
        # By its first keys, without parsing: a line the CLI starts otherwise is only taken for a whole one. The other
        # partial lines are few and hold what no whole line does, such as the tokens of one call of the model.
        return line.startswith('{"type":"stream_event","event":{"type":"content_block_delta"')

    def read(self, line: str) -> list[AgentStep]:
        """Take one line of the CLI's stream, close the input when it ends the answer, and return the steps of the agent in it."""
        event: object = None
        with contextlib.suppress(ValueError):
            event = json.loads(line)
        self._ended = False
        if isinstance(event, dict):
            if isinstance(event.get("session_id"), str):
                self._session = event["session_id"]
            if event.get("subtype") == "background_tasks_changed":
                self._background = bool(event.get("tasks"))  # the line lists every command that runs in the background now
            if event.get("subtype") == "init" and self._mcp_server_name is not None:
                servers = {server["name"]: server["status"] for server in event["mcp_servers"]}
                status = servers.get(self._mcp_server_name)
                if status != "connected":
                    # The CLI goes on without the tools, and a model then makes up that it called them.
                    self._error = f"claude did not connect to the MCP server {self._mcp_server_name}: {status}"
            if event.get("type") == "result":
                self._ended = True
                # With its input open the CLI would wait for a message forever, so the input closes at the end of
                # a turn. The messages sent up to there are still read: the CLI answers them, then exits. While a
                # background command runs the CLI stays, and takes a message at once; the end of the command
                # starts a turn, whose result closes the input.
                if not self._background:
                    self._input.close()
                if isinstance(event.get("result"), str) and event.get("is_error") is False:
                    self._texts.append(event["result"].strip())
                else:
                    self._error = f"claude failed: {event.get('result') or event.get('errors')}"
        match event:
            # The pieces of a subagent are passed over, like its whole lines.
            case {"type": "stream_event", "event": dict(piece), **rest} if rest.get("parent_tool_use_id") is None:
                return self._unfinished_steps(piece)
            case _:
                return _steps(event, self._cwd)

    def _unfinished_steps(self, piece: dict[str, object]) -> list[AgentStep]:
        """What the agent is on now, by one piece of a block it still writes: thinking, a tool call, or its text so far."""
        match piece:
            case {"type": "content_block_start", "content_block": {"type": "thinking"}}:
                return [AgentStep(tool="thinking", text="", done=False)]
            # The arguments follow piece by piece; what the call is about is read from the whole call.
            case {"type": "content_block_start", "content_block": {"type": "tool_use", "name": str(tool)}}:
                return [AgentStep(tool=tool, text="", done=False)]
            case {"type": "content_block_start"}:
                self._text = ""
            case {"type": "content_block_delta", "delta": {"type": "text_delta", "text": str(text)}}:
                self._text += text
                return [AgentStep(tool=None, text=self._text, done=False)]
            case _:
                pass
        return []

    def result(self, exit_code: int, stderr: str) -> AgentRunResult:
        """What the run gave, asked once the CLI is gone."""
        # Only in stderr of a failed exit: the same words in stdout are the agent's answer.
        if self._resumed is not None and exit_code != 0 and "No conversation found with session ID" in stderr:
            lost = f"claude lost the session {self._resumed}"
            return AgentRunResult(text=None, error=lost, agent_session_id=None, agent_session_lost=True)
        error = self._error
        # No result at the end: the run was killed or broke. Its session holds the work so far, for the agent's next
        # run to resume.
        if error is None and not (self._ended and self._session is not None and exit_code == 0):
            error = f"claude exited with {exit_code}: {stderr.strip()}"
        text = "\n\n".join(self._texts) if self._texts else None
        return AgentRunResult(text=text, error=error, agent_session_id=self._session)


def _run_argv(cwd: Path, agent_session_id: str | None, model: str | None, effort: str | None) -> list[str]:
    """The command of one run of the CLI in *cwd*; *agent_session_id*, *model* and *effort* as in `run`."""
    # A headless CLI cannot ask for a permission, so it gets them all.
    argv = ["claude", *_STREAM, "--permission-mode", "bypassPermissions", *_NO_USER_SETTINGS]
    # The CLI does not read `AGENTS.md` itself with no setting sources. Snapshot off: by default a resumed session
    # reuses the system prompt of its first run, and the app may write `AGENTS.md` again before any run.
    argv += ["--append-system-prompt", (cwd / "AGENTS.md").read_text(), "--system-prompt-snapshot", "off"]
    if model is not None:
        argv += ["--model", model]
    if effort is not None:
        argv += ["--effort", effort]
    if agent_session_id is not None:
        argv += ["--resume", agent_session_id]
    return argv


def _steps(event: object, cwd: Path) -> list[AgentStep]:
    """The pieces of text and the tool calls in one parsed line of the CLI's stream; a line of any other shape has none."""
    steps: list[AgentStep] = []
    match event:
        # A subagent's line names the tool call that started it, and that call is already a step.
        case {"type": "assistant", "message": {"content": list(content)}, **rest} if rest.get("parent_tool_use_id") is None:
            for block in content:
                match block:
                    case {"type": "text", "text": str(text)} if text.strip():
                        steps.append(AgentStep(tool=None, text=text.strip()))
                    case {"type": "tool_use", "name": str(tool), "input": dict(arguments)}:
                        # The first argument says the most: the command, the file, the pattern.
                        first = next((value for value in arguments.values() if isinstance(value, str)), "")
                        first = first.strip().partition("\n")[0].removeprefix(f"{cwd}/")
                        steps.append(AgentStep(tool=tool, text=first))
                    case _:
                        pass
    return steps


def _message(text: str) -> str:
    """One message of the user, as the line the CLI reads."""
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}})
