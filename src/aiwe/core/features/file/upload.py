"""The files of a message on their way to the app: a client sends them ahead of the message, in parts.

Until the message comes, the files of one upload lie in a folder of their own outside every project, each named by its
number in the upload.
"""

import errno
import os
import shutil
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from aiwe.core.errors import InvalidOperationError


@dataclass(frozen=True)
class UploadedFile:
    """One file of an upload, as the message names it."""

    name: str  # as the user's computer has it
    size: int  # in bytes


@dataclass(frozen=True)
class Upload:
    """The files a client sent ahead of a message, all of them, in the order of the message."""

    upload_id: UUID  # the client makes it
    files: list[UploadedFile]  # the first is file 1 of the upload

    def check_whole(self, folder: Path) -> None:
        """InvalidOperationError unless *folder*, where the parts were put together, has every file in its full size."""
        for file_number, file in enumerate(self.files, 1):
            path = folder / str(file_number)
            if not path.is_file() or path.stat().st_size != file.size:
                raise InvalidOperationError(f"{file.name} did not arrive whole: send it again")


def add_part(folder: Path, file_number: int, offset: int, data: bytes) -> None:
    """Write *data* into file *file_number* of the upload in *folder*, *offset* bytes from its start.

    The first part of a file makes the file, and the first of an upload its folder: the uploads beside it that got
    nothing for a day are then deleted. A part that comes twice changes nothing. InvalidOperationError when what comes
    before the part is not there, and when the disk is full.
    """
    path = folder / str(file_number)
    try:
        if offset == 0:
            if not folder.exists():
                _delete_abandoned(folder.parent)
                folder.mkdir(parents=True, exist_ok=True)
            path.touch()
        elif not path.is_file() or path.stat().st_size < offset:
            raise InvalidOperationError("the start of the file is no longer on the server: send it again")
        # Written at its place, not at the end: the client sends a part again when the answer to it was lost.
        with path.open("r+b") as file:
            file.seek(offset)
            file.write(data)
        os.utime(folder)  # when something last came: a write into a file does not change the time of its folder
    except OSError as e:
        if e.errno == errno.ENOSPC:
            raise InvalidOperationError("the disk of the server is full") from e
        raise


def _delete_abandoned(uploads_dir: Path) -> None:
    """Delete every upload in *uploads_dir* that got nothing for a day: its page was closed."""
    if not uploads_dir.is_dir():
        return
    for folder in uploads_dir.iterdir():
        with suppress(FileNotFoundError):  # its message came, or its user cancelled it, this very moment
            if time.time() - folder.stat().st_mtime > 24 * 60 * 60:
                # What cannot be deleted stays: it must not stop the upload that comes now.
                shutil.rmtree(folder, ignore_errors=True)
