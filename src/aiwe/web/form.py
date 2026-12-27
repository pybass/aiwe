"""The posted form as a route parameter: its text fields, and the files that came ahead of it."""

from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.requests import Request
from pydantic import TypeAdapter, ValidationError
from starlette.datastructures import UploadFile

from aiwe.core.features.file.upload import Upload


async def _read_form(request: Request) -> dict[str, str]:
    """The text fields of the form; an empty field is absent from the result."""
    return {name: value for name, value in (await request.form()).items() if isinstance(value, str) and value}


# A dependency, so the handlers stay sync and run in the threadpool: hashing a password must not block the event loop.
Form = Annotated[dict[str, str], Depends(_read_form)]


async def _read_upload(request: Request, form: Form) -> Upload | None:
    """The files of the message, which the page sent ahead of the form, from the JSON in its field `upload`; None for none."""
    # A page of an older version posts the files themselves: it must fail, and not send the message without them.
    if any(isinstance(file, UploadFile) and file.filename for file in (await request.form()).getlist("files")):
        raise HTTPException(status_code=400, detail="the app was updated: load the page again")
    value = form.get("upload")
    if value is None:
        return None
    try:
        return TypeAdapter(Upload).validate_json(value)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail="the form does not name its files") from e


FormUpload = Annotated[Upload | None, Depends(_read_upload)]
