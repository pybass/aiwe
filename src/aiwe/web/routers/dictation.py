"""The dictation of a message: the page script of voxo, and the sound that script sends."""

from typing import Annotated

from fastapi import APIRouter, Body
from fastapi.requests import Request
from fastapi.responses import Response

from aiwe.core.api import Api


def create_router(api: Api) -> APIRouter:
    """The router of a dictation; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter()

    @router.get("/voxo.js")
    def dictation_script(request: Request) -> Response:
        """The page script of voxo, which the chat page loads for a dictation.

        It posts the sound to `dictations` beside itself.
        """
        return Response(api.get_dictation_script(request.state.user), media_type="text/javascript")

    @router.post("/dictations")
    def dictate(request: Request, sound: Annotated[bytes, Body(media_type="application/octet-stream")] = b"") -> Response:
        """Pass a piece of the sound of a dictation to voxo, with the query the page script sent, and give voxo's answer.

        The answer is JSON for that script: the text the piece changed. A piece that fails is a 400 with the reason as
        text.
        """
        return Response(api.dictate(request.state.user, request.url.query, sound), media_type="application/json")

    return router
