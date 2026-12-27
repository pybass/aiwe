"""The files of a project: listing them as a tree, reading one, deleting one, and taking in those a user sends."""

import shutil
from collections.abc import Collection
from pathlib import Path
from uuid import UUID

from aiwe.core.features.file.folder import (
    File,
    FileEntry,
    delete_file,
    resolve_inside,
    save_upload,
    uploads_dropped_on_error,
)
from aiwe.core.features.file.upload import Upload, add_part
from aiwe.core.service import Service


class FileService(Service):
    """The files in the project folders, read from the disk at every call: agents change them at any time.

    A `.git` folder is never listed or read. The files of a message come in parts, and lie in `uploads_tmp/` of the data
    dir until the message comes, so a project holds no file still on its way.
    """

    def list_files(self, project_dirname: str, open_paths: Collection[str], all_files: bool) -> list[FileEntry]:
        """The folder of project *project_dirname* as a tree; empty when the folder is gone.

        Only a folder that *open_paths* names, with every folder above it in the tree, comes with its entries. With
        *all_files* the tree is the folder as it is on the disk; without, the main view that `FileEntry.tree` describes.
        """
        return FileEntry.tree(self.core.projects_dir / project_dirname, open_paths, all_files)

    def get_file_path(self, project_dirname: str, path: str) -> Path:
        """Where the file *path* of project *project_dirname* is on the disk, with every `..` and symlink resolved.

        NotFoundError when nothing is there, it is a folder, it is in a `.git` folder, or it is outside the project
        folder.
        """
        return resolve_inside(self.core.projects_dir / project_dirname, path)

    def get_file(self, project_dirname: str, path: str) -> File:
        """The file *path* of project *project_dirname*; a Markdown or text file that cannot be shown as text is BINARY.

        NotFoundError for a path that names no file the app shows, such as a folder or a path that leads out of the
        project folder.
        """
        return File.read(self.core.projects_dir / project_dirname, path)

    def delete_file(self, project_dirname: str, path: str) -> None:
        """Delete the file *path* of project *project_dirname* from the disk; a folder it leaves empty stays.

        NotFoundError for a path that names no file the app shows; InvalidOperationError for a file whose `deletable`
        is false.
        """
        delete_file(self.core.projects_dir / project_dirname, path)

    def add_upload_part(self, username: str, upload_id: UUID, file_number: int, offset: int, data: bytes) -> None:
        """Add a part to file *file_number* of the upload *upload_id* of user *username*, as `add_part` does."""
        add_part(self._upload_folder(username, upload_id), file_number, offset, data)

    def delete_upload(self, username: str, upload_id: UUID) -> None:
        """Delete what came of the upload *upload_id* of user *username*. Nothing happens when there is none."""
        # What cannot be deleted, such as a file a late part makes now, a later upload deletes.
        shutil.rmtree(self._upload_folder(username, upload_id), ignore_errors=True)

    def take_upload(self, username: str, project_dirname: str, upload: Upload | None) -> list[str]:
        """Move the files of *upload*, of user *username*, to the uploads of the project, and return their paths there.

        The paths are from the project folder, in the order of the upload; empty for None, a message with no files. The
        upload is gone after the call, a refused one too, and a refusal leaves no file in the project. The caller
        deletes the files when it refuses the message later: `uploads_dropped_on_error` does it. InvalidOperationError
        for a file that did not arrive whole, a bad file name, or a full disk.
        """
        paths: list[str] = []
        if upload is None:
            return paths
        root = self.core.projects_dir / project_dirname
        folder = self._upload_folder(username, upload.upload_id)
        try:
            upload.check_whole(folder)
            with uploads_dropped_on_error(root, paths):
                for file_number, file in enumerate(upload.files, 1):
                    paths.append(save_upload(root, file.name, folder / str(file_number)))
        finally:
            self.delete_upload(username, upload.upload_id)
        return paths

    def _upload_folder(self, username: str, upload_id: UUID) -> Path:
        """Where the files of an upload lie until its message comes. The name of the user keeps others out of it."""
        return self.core.data_dir / "uploads_tmp" / f"{username}-{upload_id}"
