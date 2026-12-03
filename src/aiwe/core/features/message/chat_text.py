"""A chat as the text file agents search: every message under a line that says who wrote it, to whom, and why."""

from aiwe.core.db.models import Answer, AnswerStatus, Message, UserMessage
from aiwe.core.features.message.prompt import with_attachments


def chat_text(title: str, chat_number: int, messages: list[Message]) -> str:
    """The chat as text: a line with its title and its number, then each message as a line in brackets and its text as written.

    *messages* is every message of the chat, in the order of their numbers. An answer an agent still writes is left
    out. The line of a message holds its number, its author and whom it is for, what it answers or was added to, and
    when it was sent, in UTC. A question of an agent comes right before the answer to it, under the same number.
    """
    answers = {message.message_number: message for message in messages if isinstance(message, Answer)}
    # By the number of the message of the user it answers: the number of the answer.
    answer_to = {
        answer.reply_to_message_number: answer.message_number
        for answer in answers.values()
        if answer.reply_to_message_number is not None
    }

    def writer(answer_number: int) -> str:
        return answers[answer_number].agent_name

    def block(message: Message, parts: list[str], text: str | None) -> str:
        line = " · ".join([str(message.message_number), *parts, f"{message.created_at:%Y-%m-%d %H:%M} UTC"])
        return f"[{line}]" if text is None else f"[{line}]\n{text}"

    blocks = [f"Chat: {title} ({chat_number})"]
    for message in messages:
        match message:
            case UserMessage():
                # A message added to an answer has no answer of its own: the agent of that answer got it.
                added = message.added_to_message_number
                parts = [f"the user to {writer(answer_to[message.message_number] if added is None else added)}"]
                if added is not None:
                    parts.append(f"added to {added}")
                blocks.append(block(message, parts, with_attachments(message.text, message.attachments)))
            case Answer():
                name = message.agent_name
                reader, answered = "the user", f"answers {message.reply_to_message_number}"
                if message.asked_by_message_number is not None:
                    reader, answered = writer(message.asked_by_message_number), "answers the question above"
                    asked = f"asked while writing {message.asked_by_message_number}"
                    blocks.append(block(message, [f"{reader} to {name}", asked], message.question))
                if message.status == AnswerStatus.WRITING:
                    continue
                parts = [f"{name} to {reader}", answered]
                if message.error is not None:
                    parts.append(f"failed: {' '.join(message.error.split())}")  # on one line, as the rest of it
                blocks.append(block(message, parts, message.text))
    return "\n\n".join(blocks) + "\n"
