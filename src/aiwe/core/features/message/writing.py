"""The state of an answer while its agent writes it."""

import threading
from dataclasses import dataclass, field

from aiwe.core.db.models import MessageKey
from aiwe.core.features.agent.contract import AgentStep, Kill, Send


@dataclass
class AnswerWriting:
    """The writing of one answer that goes on now; its fields are guarded by the lock of `MessageService`."""

    thread: threading.Thread  # the thread the agent writes in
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
