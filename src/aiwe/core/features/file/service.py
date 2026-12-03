"""The files of a project: listing them as a tree, reading one, and deleting one."""

from collections.abc import Collection
from pathlib import Path

from aiwe.core.features.file.folder import File, FileEntry, delete_file, resolve_inside
from aiwe.core.service import Service


class FileService(Service):
    """The files in the project folders, read from the disk at every call: agents change them at any time.

    A `.git` folder is never listed or read.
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
