"""Errors core raises on purpose. Each client maps them to its own vocabulary, such as an HTTP status."""


class AiweError(Exception):
    """Base of everything core raises on purpose."""


class UnauthorizedError(AiweError):
    """No live session is behind the token."""


class ForbiddenError(AiweError):
    """The user may not do this."""


class NotFoundError(AiweError):
    """What the caller named is not there: a user, a project, a chat, a message, an agent or a file."""


class InvalidOperationError(AiweError):
    """The operation a caller asked for would break a rule of the model."""
