"""A chat as the text file agents search: every message under a line that says who wrote it, to whom, and why."""

from aiwe.core.db.models import Answer, Message, MessageStatus, UserMessage
from aiwe.core.features.message.prompt import with_attachments


def chat_text(title: str, chat_id: int, messages: list[Message], agent_names: dict[int, str]) -> str:
    """The chat as text: a line with its title, then each message as a line in brackets and its text as written.

    *messages* is every message of the chat, in the order of their ids. *agent_names* is the name of every agent
    that writes in it, by the id of the agent. An answer an agent still writes is left out. The line of a message
    holds its id, its author and whom it is for, what it answers or was added to, and when it was sent, in UTC. A
    question of an agent comes right before the answer to it, under the same id.
    """
    answers = {message.id: message for message in messages if isinstance(message, Answer)}
    # By the message of the user it answers.
    answer_to = {answer.reply_to_id: answer.id for answer in answers.values() if answer.reply_to_id is not None}

    def writer(answer_id: int) -> str:
        return agent_names[answers[answer_id].agent_id]

    def block(message: Message, parts: list[str], text: str | None) -> str:
        line = " · ".join([str(message.id), *parts, f"{message.created_at:%Y-%m-%d %H:%M} UTC"])
        return f"[{line}]" if text is None else f"[{line}]\n{text}"

    blocks = [f"Chat: {title} ({chat_id})"]
    for message in messages:
        match message:
            case UserMessage():
                # A message added to an answer has no answer of its own: the agent of that answer got it.
                added = message.added_to_id
                parts = [f"the user to {writer(answer_to[message.id] if added is None else added)}"]
                if added is not None:
                    parts.append(f"added to {added}")
                blocks.append(block(message, parts, with_attachments(message.text, message.attachments)))
            case Answer():
                name = agent_names[message.agent_id]
                reader, answered = "the user", f"answers {message.reply_to_id}"
                if message.parent_answer_id is not None:
                    reader, answered = writer(message.parent_answer_id), "answers the question above"
                    asked = f"asked while writing {message.parent_answer_id}"
                    blocks.append(block(message, [f"{reader} to {name}", asked], message.question))
                if message.status == MessageStatus.WRITING:
                    continue
                parts = [f"{name} to {reader}", answered]
                if message.error is not None:
                    parts.append(f"failed: {' '.join(message.error.split())}")  # on one line, as the rest of it
                blocks.append(block(message, parts, message.text))
    return "\n\n".join(blocks) + "\n"
