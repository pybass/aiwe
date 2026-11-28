from dataclasses import dataclass


@dataclass(frozen=True)
class DictationState:
    """Whether a dictation can start now, and with what; asked of voxo at every call, never stored."""

    url: str | None  # the address of voxo the app was given; None = voxo is not set
    models: list[str]  # the speech models a dictation can use now, by the name voxo gives each
    problem: str | None  # why no dictation can start now; None = one can
