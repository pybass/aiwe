"""The state of an answer while its agent writes it, or while it waits for its agent."""

import threading
from dataclasses import dataclass, field

from aiwe.core.db.models import MessageKey
from aiwe.core.features.agent.contract import AgentStep, Kill, Send


@dataclass
class AnswerWriting:
    """The writing of one answer that goes on now or waits for its agent; guarded by the lock of `MessageService`."""

    thread: threading.Thread  # the thread the agent writes in
    agent_name: str
    # An answer to a question only: the answer to the user whose agent asked the question. None = an answer to the user.
    asking_answer_key: MessageKey | None
    # An answer to the user only: what `aiwe ask` and `aiwe title` of its agent name the answer by. None once the agent
    # is gone, so nothing is asked for an answer that ends.
    answer_token: str | None
    kill: Kill | None = None  # None until the agent has started
    send: Send | None = None  # None until the agent has started
    added: list[str] = field(default_factory=list)  # the user's messages added to this answer so far, in order
    # What the agent has done so far, for the page to show. Only the last step may be one the agent is still on.
    steps: list[AgentStep] = field(default_factory=list)
    # Why the agent is being stopped, as the error its answer will keep. None = it may go on. An agent that starts
    # after that is killed at once.
    stop_reason: str | None = None

    def takes_messages(self) -> bool:
        """Whether a message of the user may go into this answer: not into one to another agent, or one that ends."""
        return self.answer_token is not None and self.stop_reason is None

    def add(self, text: str) -> bool:
        """Give the agent message *text* of the user into this answer; False when the agent takes no more.

        An agent that has not started gets the message once it does.
        """
        if self.send is not None and not self.send(text):
            return False
        self.added.append(text)
        return True
