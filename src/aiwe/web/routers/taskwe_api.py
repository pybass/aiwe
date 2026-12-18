"""What the server of taskwe calls for its users. The token the two apps share opens it, not a sign-in."""

from typing import Annotated

from fastapi import APIRouter, Header
from pydantic import BaseModel

from aiwe.core.api import Api
from aiwe.core.db.models import AnswerStatus


class UserReply(BaseModel):
    """What taskwe may know of a user."""

    chat_open: bool  # the admin of aiwe set an agent that answers the user


class AnswerRequest(BaseModel):
    """A message of a user to their agent."""

    user_token: str  # the agent calls the tools of taskwe with it, as `Authorization: Bearer`
    instructions: str  # the system prompt of the agent
    prompt: str  # all the agent knows: the new message, with the last messages and the drafts


class AnswerReply(BaseModel):
    """Where the latest answer to a user is."""

    status: AnswerStatus
    text: str | None  # the whole answer; None while the status is not `done`
    error: str | None  # why the answer failed, in words for the user; None while the status is not `failed`


def create_router(api: Api) -> APIRouter:
    """The router of `/api/taskwe/`; the token in `Authorization: Bearer` is the only check, and a 403 refuses another."""
    router = APIRouter(prefix="/api/taskwe/users/{username}")

    @router.get("")
    def user(username: str, authorization: Annotated[str, Header()] = "") -> UserReply:
        """Tell whether the chat is open to the user; it is not for a username aiwe does not know."""
        return UserReply(chat_open=api.is_taskwe_chat_open(authorization.removeprefix("Bearer "), username))

    @router.post("/answer", status_code=202)
    def answer_start(username: str, body: AnswerRequest, authorization: Annotated[str, Header()] = "") -> None:
        """Have the agent of the user answer a message, and return at once.

        A message aiwe refuses is a 400 with the reason as text: the user has no agent, or it still writes the last answer.
        """
        token = authorization.removeprefix("Bearer ")
        api.start_taskwe_answer(token, username, body.user_token, body.instructions, body.prompt)

    @router.get("/answer")
    def answer(username: str, authorization: Annotated[str, Header()] = "") -> AnswerReply:
        """Give the latest answer to the user: `writing`, `done` or `failed`. A 404 when aiwe knows none, as after its restart."""
        latest = api.get_taskwe_answer(authorization.removeprefix("Bearer "), username)
        return AnswerReply(status=latest.status, text=latest.text, error=latest.error)

    @router.post("/answer/stop", status_code=202)
    def answer_stop(username: str, authorization: Annotated[str, Header()] = "") -> None:
        """Stop the agent that answers the user, and return at once. The answer fails when the agent is gone, in seconds."""
        api.stop_taskwe_answer(authorization.removeprefix("Bearer "), username)

    return router
