"""The text an agent gets with a message of the user or a question of another agent."""


def with_attachments(text: str, attachments: list[str]) -> str:
    """The message *text* of the user as an agent gets it: the text, then the paths of the files sent with it."""
    if not attachments:
        return text
    return text + "\n\nAttached files:\n" + "\n".join(f"- {path}" for path in attachments)


def build_prompt(
    missed: list[tuple[str | None, str]], new_text: str, seen_error: str | None, asking: str | None, untitled: bool
) -> str:
    """The new text *new_text* for the agent, after what it has not seen of the chat.

    *missed* is the messages the agent has not seen, in the order of the chat: the name of the agent that wrote each,
    None = the user, and its text. *seen_error* is why the agent's last answer in the chat failed, such as the user's
    stop; None = it is done, or the agent wrote none. *asking* is the name of the agent that asks *new_text*; None =
    it is a message of the user. *untitled* tells the agent to name the chat, which has no title.
    """
    notes = []
    if untitled:
        # Told with every message until the chat has a title: the agent may wait for a message that tells the topic.
        # The whole rule is here, not in `AGENTS.md`: an agent needs it only while the chat has no title.
        notes.append(
            'This chat has no title yet. Once you know what it is about, name it: `aiwe title "<title>"`. Write a'
            " few words in the language of the user, with no quotes in them and no period at the end, such as"
            " `Meals for the week`. The command works once, and after that only the user changes the title: do not"
            " name the chat after a greeting or a test message, wait for the message that tells the topic."
        )
    if seen_error is not None:
        # The session holds the unfinished work with no mark on it: untold, the agent may just go on with it.
        notes.append(
            f"You did not finish your last answer in this chat: {seen_error}. What you did for it stays, the changed"
            " files included."
        )
    if asking is not None:
        # Untold, the agent would write for the user, and may try to ask in its turn.
        notes.append(
            f"{asking}, another agent in this chat, asks you a question while it writes its answer to the user. Your"
            f" answer goes to {asking}, not to the user. You cannot ask another agent yourself."
        )
    author = "the user" if asking is None else asking
    if missed:
        notes.append(
            "This chat has messages you have not seen. Each part below starts with its author in brackets: the user,"
            f" or the name of an agent. Read them, then answer the last part: what {author} wrote to you."
        )
    if not notes:
        return new_text
    parts = [f"[{name or 'the user'}]\n{text}" for name, text in missed]
    return "\n\n".join([" ".join(notes), *parts, f"[{author}, to you]\n{new_text}"])
