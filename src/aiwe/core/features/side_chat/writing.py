import threading
from dataclasses import dataclass, field

from aiwe.core.features.agent.contract import AgentStep, Kill


@dataclass
class SideWriting:
    """The writing of one answer in a side chat that goes on now; guarded by the lock of `SideChatService`."""

    thread: threading.Thread  # the thread the agent writes in
    kill: Kill | None = None  # None until the agent has started
    # What the agent has done so far, for the page to show. Only the last step may be one the agent is still on.
    steps: list[AgentStep] = field(default_factory=list)
    # Why the agent is being stopped, as the error its answer will keep. None = it may go on.
    stop_reason: str | None = None

    def stop(self, reason: str) -> None:
        """Stop the agent for *reason*; a reason it already has stays. One that has not started is killed once it does."""
        if self.stop_reason is None:
            self.stop_reason = reason
        if self.kill is not None:
            self.kill()

    def add_step(self, step: AgentStep) -> None:
        """Keep *step* as the last one, in place of the step the agent was still on."""
        if self.steps and not self.steps[-1].done:
            self.steps.pop()
        self.steps.append(step)
