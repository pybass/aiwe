"""An answer an agent writes to a user of taskwe, and where it is now. Both live only in memory."""

import threading
from dataclasses import dataclass

from aiwe.core.db.models import AnswerStatus
from aiwe.core.features.agent.contract import AgentRunResult, Kill


@dataclass(frozen=True)
class TaskweAnswer:
    """Where the latest answer to a user of taskwe is at one moment."""

    status: AnswerStatus
    text: str | None  # the whole answer; None while it is not `done`
    error: str | None  # why it failed; None while it is not `failed`


@dataclass
class AnswerRun:
    """The run that writes one answer, and what it gave; its fields are guarded by the lock of `TaskweService`."""

    agent_name: str  # the agent that writes; it keeps this name until it has ended
    thread: threading.Thread | None = None  # None only until the thread is made
    kill: Kill | None = None  # None until the agent has started
    stop_reason: str | None = None  # why the agent is being stopped, as the error of the answer; None = it may go on
    result: AgentRunResult | None = None  # None while the agent writes

    def stop(self, reason: str) -> None:
        """End the agent for *reason*, at once or as soon as it has started; a reason it already has stays."""
        if self.stop_reason is None:
            self.stop_reason = reason
        if self.kill is not None:
            self.kill()

    def answer(self) -> TaskweAnswer:
        """Where the answer is now. A failed one gives no part of its text, and so does one that was stopped as it ended."""
        if self.result is None:
            return TaskweAnswer(AnswerStatus.WRITING, text=None, error=None)
        # The stop first: of a killed agent its own error would only name the exit code.
        error = self.stop_reason or self.result.error
        if error is None and not self.result.text:
            error = "the agent ended with no answer"
        if error is not None:
            return TaskweAnswer(AnswerStatus.FAILED, text=None, error=error)
        return TaskweAnswer(AnswerStatus.DONE, self.result.text, error=None)
