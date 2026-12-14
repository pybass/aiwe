"""What the adapters of the CLI agents share: their options, the check that a CLI answers, its update, and one run."""

import contextlib
import os
import queue
import shutil
import signal
import subprocess
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import IO, Protocol

from aiwe.core.db.models import Agent
from aiwe.core.errors import InvalidOperationError
from aiwe.core.features.agent.contract import AgentCheck, AgentRunListener, AgentRunResult, AgentStep, CliUpdate

CHECK_PROMPT = "Reply with one word: ok"


class CliTalk(Protocol):
    """The talk with one CLI in one run, in the words of that CLI; each adapter writes its own.

    `send` is called from any thread. Everything else runs on the thread that reads the output of the CLI.
    """

    def is_partial(self, line: str) -> bool:
        """Whether *line* of the CLI's output holds only a piece of a block that a later line gives whole."""
        ...

    def read(self, line: str) -> list[AgentStep]:
        """Take one line of the CLI's output, go on with the talk as it says, and return the steps of the agent in it."""
        ...

    def send(self, text: str) -> bool:
        """Give the agent one more message of the user and return at once; False once the agent takes no more."""
        ...

    def result(self, exit_code: int, stderr: str) -> AgentRunResult:
        """What the run gave, asked once the CLI is gone: a run that was killed or broke is a result with `error`."""
        ...


def run_cli(
    argv: list[str], cwd: Path, env: dict[str, str], listener: AgentRunListener, open_talk: Callable[[CliInput], CliTalk]
) -> AgentRunResult:
    """Run the CLI *argv* in the folder *cwd* until it exits, and return the result of its talk.

    *open_talk* gets the input of the CLI once it runs, and writes the first lines there; the CLI exits only once the
    talk closes that input. *listener* hears the start of the CLI, every line of its output as it comes with the steps
    the talk read out of it, and its exit. Of a line the talk calls partial it hears only the steps: a CLI prints
    hundreds of them for one text, and each text comes whole in a later line. A CLI that is not in the PATH is a
    result with `error`, and *listener* hears nothing of it.
    """
    binary = shutil.which(argv[0])
    if binary is None:
        return AgentRunResult(text=None, error=f"{argv[0]} is not in the PATH of the app", agent_session_id=None)
    argv = [binary, *argv[1:]]
    with subprocess.Popen(  # noqa: S603 -- fixed argv, resolved binary, no shell; the prompt only travels over stdin
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,  # the CLI leads a process group of its own
    ) as proc:
        if proc.stdin is None or proc.stdout is None or proc.stderr is None:
            raise RuntimeError("Popen gave no pipes")
        stderr_pipe = proc.stderr
        group = _ProcessGroup(proc.pid)
        cli_input = CliInput(proc.stdin)
        try:
            talk = open_talk(cli_input)
            listener.started(argv, group.kill, talk.send)
            # Read in a thread: a full stderr pipe would stop the CLI while this thread reads stdout.
            stderr_parts: list[str] = []
            drain = threading.Thread(target=lambda: stderr_parts.append(stderr_pipe.read()))
            drain.start()
            for line in proc.stdout:
                if not talk.is_partial(line):
                    listener.event(line.removesuffix("\n"))
                for step in talk.read(line):
                    listener.step(step)
            drain.join()
            proc.wait()
        finally:
            group.end()
            cli_input.end()  # after the kill: a write that waits for the CLI breaks once the CLI is gone
    stderr = "".join(stderr_parts)
    listener.exited(proc.returncode, stderr)
    return talk.result(proc.returncode, stderr)


def check_cli(agent: Agent, home_variable: str, argv: list[str]) -> AgentCheck:
    """Run the CLI once in an empty folder, with the agent's home in *home_variable* when it has one."""
    binary = shutil.which(argv[0])
    if binary is None:
        return AgentCheck(ok=False, output=f"{argv[0]} is not in the PATH of the app")
    env = cli_env(agent, home_variable)
    with tempfile.TemporaryDirectory() as cwd:
        try:
            # stdin is closed: both CLIs read a piped stdin as more of the prompt, and would wait for it.
            proc = subprocess.run(  # noqa: S603 -- fixed argv, resolved binary, no shell
                [binary, *argv[1:]],
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return AgentCheck(ok=False, output="no answer in 2 minutes")
    if proc.returncode != 0:
        return AgentCheck(ok=False, output=proc.stderr.strip() or proc.stdout.strip() or f"exited with {proc.returncode}")
    return AgentCheck(ok=True, output=proc.stdout.strip())


def update_cli(argv: list[str]) -> CliUpdate:
    """Run the update command *argv* of a CLI, in the environment of the app, and give what it printed.

    The command replaces the CLI on the server for every user of the account, not for one agent. Up to 10 minutes.
    """
    binary = shutil.which(argv[0])
    if binary is None:
        return CliUpdate(ok=False, output=f"{argv[0]} is not in the PATH of the app")
    try:
        # stderr into stdout: the output reads in the order the command printed it.
        proc = subprocess.run(  # noqa: S603 -- fixed argv, resolved binary, no shell
            [binary, *argv[1:]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=600,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        # What it printed so far comes as bytes, `text` or not.
        printed = e.output.decode(errors="replace") if isinstance(e.output, bytes) else ""
        return CliUpdate(ok=False, output=f"{printed}\nno end in 10 minutes".strip())
    output = proc.stdout.strip()
    if proc.returncode != 0:
        return CliUpdate(ok=False, output=output or f"exited with {proc.returncode}")
    return CliUpdate(ok=True, output=output)


def cli_env(agent: Agent, home_variable: str) -> dict[str, str]:
    """The environment of the agent's CLI: that of the app, with the agent's home in *home_variable* when it has one."""
    env = dict(os.environ)
    if "home_dir" in agent.options:
        env[home_variable] = agent.options["home_dir"]
    return env


def validate_cli_options(options: dict[str, str]) -> None:
    """Refuse options a CLI agent cannot hold.

    A CLI takes one option, `home_dir`: the absolute path of an existing folder, the CLI's home that holds another
    login. InvalidOperationError for any other key, and for a `home_dir` that is not such a path.
    """
    # A mistyped key must not pass: without `home_dir` the agent runs with the login of the server's account.
    for key in options:
        if key != "home_dir":
            raise InvalidOperationError(f"a CLI agent has no option {key}: it takes home_dir")
    home_dir = options.get("home_dir")
    if home_dir is not None and not (Path(home_dir).is_absolute() and Path(home_dir).is_dir()):
        raise InvalidOperationError(f"{home_dir} is not the absolute path of an existing folder")


class CliInput:
    """The stdin of a running CLI: lines written by a thread of its own.

    A write waits while the CLI does not read. Neither the thread that reads the CLI's output nor any other caller of
    `write` may wait with it.
    """

    def __init__(self, stdin: IO[str]) -> None:
        self._lock = threading.Lock()  # guards `_open`, and with it the order of the queue: no line after the close
        self._open = True
        self._queue: queue.SimpleQueue[str | None] = queue.SimpleQueue()  # the lines to write; None = close the pipe
        self._thread = threading.Thread(target=self._write, args=(stdin,))
        self._thread.start()

    def write(self, line: str) -> bool:
        """Give the CLI one more line, without its line break, and return at once; False once the input is closed."""
        with self._lock:
            if self._open:
                self._queue.put(line + "\n")
            return self._open

    def close(self) -> None:
        """Take no more lines, and close the pipe once those taken are written; returns at once."""
        with self._lock:
            if self._open:
                self._open = False
                self._queue.put(None)

    def end(self) -> None:
        """Close, and wait until the pipe is closed."""
        self.close()
        self._thread.join()

    def _write(self, stdin: IO[str]) -> None:
        """The body of the thread: write the queued lines to *stdin* in order, and close it at the None."""
        # The CLI quit before it read a line: its exit code and stderr say why.
        with contextlib.suppress(BrokenPipeError), stdin:
            while (line := self._queue.get()) is not None:
                stdin.write(line)
                stdin.flush()


class _ProcessGroup:
    """The process group a running CLI leads; signals go to it, never to a process found by name.

    The server's account runs the same CLI for itself. The commands the CLI runs for the agent are in groups of their
    own, out of reach from here: only the CLI ends them, and it does so on SIGTERM, not on SIGKILL.
    """

    def __init__(self, group_id: int) -> None:
        self._group_id = group_id
        # No signal comes after the end: the id of a group that is gone may pass to any other process.
        self._lock = threading.Lock()
        self._over = False
        self._killing = False

    def kill(self) -> None:
        """Ask the CLI to end, and kill it if it has not within 5 seconds; returns at once."""
        with self._lock:
            if self._over or self._killing:
                return
            self._killing = True
            self._signal(signal.SIGTERM)
        timer = threading.Timer(5, self._force)
        timer.daemon = True  # an app that exits meanwhile does not wait for it
        timer.start()

    def end(self) -> None:
        """Kill what the CLI left in its group, and turn `kill` into a no-op."""
        with self._lock:
            self._signal(signal.SIGKILL)
            self._over = True

    def _force(self) -> None:
        """Kill the group unless it has ended; the timer of `kill` calls it."""
        with self._lock:
            if not self._over:
                self._signal(signal.SIGKILL)

    def _signal(self, number: int) -> None:
        """Send signal *number* to the group; nothing happens when the group is gone. The lock is held."""
        # The whole group has exited already: macOS says EPERM, not ESRCH, when only the zombie leader is left.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self._group_id, number)
