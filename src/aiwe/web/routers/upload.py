"""The files of a message, which the form of a chat sends ahead of the message, in parts."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Path, Query
from fastapi.requests import Request

from aiwe.core.api import Api


def create_router(api: Api) -> APIRouter:
    """The router of the uploads; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter()

    @router.post("/projects/{project_dirname}/uploads/{upload_id}/files/{file_number}", status_code=204)
    def upload_part(
        request: Request,
        project_dirname: str,
        upload_id: UUID,
        file_number: Annotated[int, Path(ge=1)],
        offset: Annotated[int, Query(ge=0)],
        data: Annotated[bytes, Body(media_type="application/octet-stream")] = b"",
    ) -> None:
        """Add a part of a file to an upload of the user: the body is the bytes of the file from `offset` on.

        A part may be posted again. The form that sends the message then names the upload in its field `upload`.
        """
        api.add_upload_part(request.state.user, project_dirname, upload_id, file_number, offset, data)

    @router.post("/uploads/{upload_id}/delete", status_code=204)
    def upload_delete(request: Request, upload_id: UUID) -> None:
        """Delete an upload of the user that was cancelled or failed, or whose message was refused."""
        api.delete_upload(request.state.user, upload_id)

    return router
