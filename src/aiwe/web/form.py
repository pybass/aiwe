"""The posted form as a route parameter: its text fields, and its files."""

from collections.abc import AsyncIterator
from typing import Annotated, BinaryIO

from fastapi import Depends
from fastapi.requests import Request
from starlette.datastructures import UploadFile


async def _read_form(request: Request) -> dict[str, str]:
    """The text fields of the form; an empty field is absent from the result."""
    return {name: value for name, value in (await request.form()).items() if isinstance(value, str) and value}


# A dependency, so the handlers stay sync and run in the threadpool: hashing a password must not block the event loop.
Form = Annotated[dict[str, str], Depends(_read_form)]


async def _read_files(request: Request) -> AsyncIterator[list[tuple[str, BinaryIO]]]:
    """The files of the field `files`, each as its name and its open file, closed when the request is over."""
    # Nothing else closes a form that FastAPI did not parse itself.
    async with request.form() as form:
        # A browser posts a file field left empty as one file with no name.
        yield [(file.filename, file.file) for file in form.getlist("files") if isinstance(file, UploadFile) and file.filename]


Files = Annotated[list[tuple[str, BinaryIO]], Depends(_read_files)]
