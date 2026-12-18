"""What the agents give and take: the models of an agent and the one set for it, a check of it, an update of its CLI, a run."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class AgentModel:
    """A model the CLI of an agent offers to its login; kept in memory, never stored."""

    name: str  # what the CLI takes as its model argument
    title: str
    efforts: list[str]  # the effort levels the CLI takes for the model; empty = it has no effort setting
    is_default: bool  # the CLI names it as the model it runs on when given none
    default_effort: str | None  # the level the CLI names as the model's own; None = it names none

    def start_effort(self) -> str | None:
        """The level a new pick of the model starts on: its own, else `medium`, else its first; None = it has no levels."""
        if self.default_effort is not None:
            return self.default_effort
        return "medium" if "medium" in self.efforts else next(iter(self.efforts), None)

    def effort_choices(self) -> list[str | None]:
        """What a setting of the model may name as its effort: each of its levels, or None alone when it has none."""
        return [*self.efforts] if self.efforts else [None]


@dataclass(frozen=True)
class ModelSetting:
    """What an agent writes with in one scope, the app, a project or a chat, and what a form may set there.

    Only the scope's own model and effort are stored, as a row in `model_settings`. The rest is worked out at each read.
    """

    models: list[AgentModel]  # what the agent's CLI offers now; empty = it gave no list, and nothing can be set
    model: str | None  # the scope's own model, one of `models` by name; None = it sets none, or one the CLI no longer offers
    effort: str | None  # the scope's own effort, a level of `model`; None = it sets no model, or the model has no levels
    # What the agent writes with while the scope sets no model: the setting of the nearest wider scope that has one,
    # else the choice of its CLI. That is the model `models` marks as the CLI's own, or the first one, at the level
    # `AgentModel.start_effort` gives. None for both = the CLI gave no list, and chooses itself.
    default_model: str | None
    default_effort: str | None

    def used(self) -> tuple[str | None, str | None]:
        """The model and the effort the agent writes with in the scope: its own, else the default."""
        return (self.model, self.effort) if self.model is not None else (self.default_model, self.default_effort)


@dataclass(frozen=True)
class AgentCheck:
    """What one check of an agent gave; shown to the admin, never stored."""

    ok: bool
    output: str  # the agent's answer, or why the check failed


@dataclass(frozen=True)
class CliUpdate:
    """What one update of a CLI gave; shown to the admin, never stored."""

    ok: bool  # the update command exited with 0; with no newer version it changes nothing and is ok too
    output: str  # what the update command printed, or why it did not run


# Ends a running agent and the commands it started, from any thread. It returns at once, and the run then ends as
# failed; a no-op once the run is over.
type Kill = Callable[[], None]

# Gives a running agent one more message of the user, from any thread, and returns at once. The agent takes it at its
# next step, or answers it in a turn of its own right after its answer. False once the agent takes no more: it gave
# its answer and waits for no command it left running in the background, or the run is over.
type Send = Callable[[str], bool]


@dataclass(frozen=True)
class McpServer:
    """The one source of tools of an agent that runs with no access to the server it runs on."""

    name: str  # the CLI names the tools by it, such as `mcp__taskwe__save_draft`: lowercase letters
    url: str  # where it speaks MCP over HTTP
    token: str  # what it gets with every request, as `Authorization: Bearer`; a secret, so it goes on no command line


@dataclass(frozen=True)
class AgentStep:
    """One thing an agent did or does now in a run that still goes on; shown while the agent writes, never stored."""

    tool: str | None  # the tool the agent called, or `thinking` while it thinks; None = a piece of its text
    # The piece of text. For a tool: what the call is about, cut to one line, without the path of the project folder
    # at its start. That is the tool's first text argument with Claude, and the command, the changed files or the
    # search query with Codex; empty when the call has none.
    text: str
    # False = the agent is still on it, and the next step of the run takes its place: the text written so far, a tool
    # call whose arguments the agent still writes, or thinking.
    done: bool = True


@dataclass(frozen=True)
class AgentRunListener:
    """What the caller of an agent run hears while the CLI works, on the thread that started the run."""

    # The CLI runs, as the command it is given here; it has not read its prompt yet.
    started: Callable[[list[str], Kill, Send], None]
    # One line of the CLI's output stream, as it came, without its line break. A line that holds only a piece of a
    # block is left out: a later line gives the block whole.
    event: Callable[[str], None]
    # One thing the agent did or does now, read out of the line the CLI printed last; most lines hold none.
    step: Callable[[AgentStep], None]
    # The CLI is gone: its exit code, then all of its stderr. A negative code is the number of the signal that killed it.
    exited: Callable[[int, str], None]


@dataclass(frozen=True)
class AgentRunResult:
    """What one run of an agent gave; the app stores it on the agent's answer."""

    # The answer, to the prompt and to what the user sent after it. A failed run keeps the part it finished: None when
    # it finished none.
    text: str | None
    error: str | None  # why the run failed; None when it is done
    # The agent's own session the run was in, such as the session of a CLI, for the agent's next run in the chat to
    # resume. None when the run did not get far enough to say.
    agent_session_id: str | None
    agent_session_lost: bool = False  # the agent no longer has the session it was asked to resume, so nothing ran
