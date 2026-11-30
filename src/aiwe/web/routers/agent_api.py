"""What `aiwe ask` and `aiwe title` of an agent call. The token of the agent's answer opens it, not a sign-in."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Header
from fastapi.concurrency import run_in_threadpool
from fastapi.requests import Request
from pydantic import BaseModel

from aiwe.core.api import Api
from aiwe.core.db.models import MessageStatus


class AskRequest(BaseModel):
    """A question of an agent to another agent."""

    agent: str  # the name of the agent to ask
    text: str  # the question


class AskReply(BaseModel):
    """What the asked agent gave: its answer, or why it failed."""

    text: str | None  # the answer; of a failed one, the part the agent finished; None when it finished none
    error: str | None  # why the asked agent failed; None = the answer is done


class TitleRequest(BaseModel):
    """The title an agent gives its chat."""

    title: str


def create_router(api: Api) -> APIRouter:
    """The router of `/api/ask` and `/api/title`; the token in the request is their only check."""
    router = APIRouter()

    @router.post("/api/ask")
    async def ask(request: Request, body: AskRequest, authorization: Annotated[str, Header()] = "") -> AskReply:
        """Ask another agent for the agent whose token is in `Authorization: Bearer`, and wait for the answer.

        The answer may take many minutes. A question the app refuses is a 400 or a 403 with the reason as text. A client that
        leaves before the answer stops the asked agent.
        """
        token = authorization.removeprefix("Bearer ")
        answer = await run_in_threadpool(api.ask, token, body.agent, body.text)
        # Async, and a look every half second: a route in the threadpool cannot see that its client has left.
        while answer.status == MessageStatus.WRITING:
            if await request.is_disconnected():
                api.drop_ask(token, answer.id)
                break
            await asyncio.sleep(0.5)
            answer = api.get_asked_answer(token, answer.id)
        return AskReply(text=answer.text, error=answer.error)

    @router.post("/api/title", status_code=204)
    def title(body: TitleRequest, authorization: Annotated[str, Header()] = "") -> None:
        """Name the chat of the agent whose token is in `Authorization: Bearer`, while the chat has no title.

        A title the app refuses is a 400 with the reason as text.
        """
        api.name_chat(authorization.removeprefix("Bearer "), body.title)

    return router
