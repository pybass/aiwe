"""A project folder as the app shows it: its files as a tree, and one file with its text. Also a file a user uploads or deletes.

`.aiwe` in a project folder is the app's own place, outside the history. The tree of all files shows it like any other
folder; the main view shows only its uploads and drafts.
"""

import errno
import shutil
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from aiwe.core.errors import InvalidOperationError, NotFoundError

UPLOADS_DIR = ".aiwe/uploads"  # from the project folder: the files users sent with their messages
# The suffix of each sound file the app plays, and its media type. Python would guess the type by the files of the server:
# on a Mac it gives `audio/mp4a-latm` for `.m4a`, which a browser may refuse to play.
SOUND_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
}


class Special(StrEnum):
    """A file or folder the main view of a tree sets apart from the others, as its path from the project folder."""

    README = "README.md"
    RULES = "RULES.md"
    SERVER_RULES = "SERVER-RULES.md"  # the app makes it only in the system project, but sets it apart in any
    UPLOADS = UPLOADS_DIR
    DRAFTS = ".aiwe/drafts"


@dataclass(frozen=True)
class FileEntry:
    """One file or folder of a project, as a tree of the folder lists it."""

    name: str
    path: str  # from the project folder, with `/` between the parts: `recipes/menu.md`
    is_dir: bool
    special: Special | None  # set only in the main view; None = an entry like any other
    children: list[FileEntry]  # the entries of an open folder; empty for a file, a closed folder, and a symlinked one

    @staticmethod
    def tree(root: Path, open_paths: Collection[str], all_files: bool) -> list[FileEntry]:
        """The project folder *root* as a tree; empty when *root* is gone.

        With *all_files* the tree is the folder as it is on the disk. Without, it is the main view, made for a person:
        the special files first, then the folders and the files of the project, then the special folders. It leaves out
        `AGENTS.md` of *root*, every name that starts with a dot, and every folder that holds nothing but such names.

        A folder comes with its entries only when *open_paths* names it and every folder above it in the tree, each by
        its path from *root*: a folder may hold thousands of files, and only what the user opened is read. No `.git`
        folder is in the tree.
        """
        if not root.is_dir():
            return []
        entries = FileEntry._entries(root, root, open_paths, all_files)
        if all_files:
            return entries
        set_apart = [
            FileEntry._entry(root, root / special, open_paths, all_files, special)
            for special in Special
            if (root / special).exists() and not _is_empty_folder(root / special)
        ]
        return [entry for entry in set_apart if not entry.is_dir] + entries + [entry for entry in set_apart if entry.is_dir]

    @staticmethod
    def _entries(root: Path, folder: Path, open_paths: Collection[str], all_files: bool) -> list[FileEntry]:
        """The entries of *folder*: folders first, then files, both by name. `.aiwe` of *root* comes last.

        Without *all_files* it leaves out what the main view hides, and the special entries.
        """
        entries = []
        for path in sorted(folder.iterdir(), key=lambda p: (p == root / ".aiwe", not p.is_dir(), p.name.casefold())):
            # A symlink that leads nowhere does not exist.
            if path.name == ".git" or not path.exists():
                continue
            rel = path.relative_to(root).as_posix()
            if not all_files and (path.name.startswith(".") or rel == "AGENTS.md" or rel in Special or _is_empty_folder(path)):
                continue
            entries.append(FileEntry._entry(root, path, open_paths, all_files, None))
        return entries

    @staticmethod
    def _entry(root: Path, path: Path, open_paths: Collection[str], all_files: bool, special: Special | None) -> FileEntry:
        """The entry of *path*, with its own entries when *open_paths* names it and it is a folder."""
        is_dir = path.is_dir()
        rel = path.relative_to(root).as_posix()
        # A symlinked folder is not entered: it may lead out of the project, or back to a parent and never end.
        entered = is_dir and not path.is_symlink() and rel in open_paths
        children = FileEntry._entries(root, path, open_paths, all_files) if entered else []
        return FileEntry(name=path.name, path=rel, is_dir=is_dir, special=special, children=children)


class FileKind(StrEnum):
    """How a file is shown to the user."""

    MARKDOWN = "markdown"
    IMAGE = "image"
    SOUND = "sound"
    PDF = "pdf"
    TEXT = "text"
    BINARY = "binary"  # no way to show it: the user may only download it


@dataclass(frozen=True)
class File:
    """One file of a project, with its text when it is shown as text."""

    path: str  # from the project folder, with `/` between the parts, every `..` and symlink resolved
    kind: FileKind
    size: int  # in bytes
    modified_at: datetime  # when its content last changed, in UTC
    deletable: bool  # whether `delete_file` takes it
    text: str | None  # the content of a MARKDOWN or TEXT file; None for any other kind

    @staticmethod
    def read(root: Path, path: str) -> File:
        """The file *path* of the project folder *root*; a Markdown or text file that cannot be shown as text is BINARY.

        NotFoundError for a path that names no file the app shows, such as a folder or a path that leads out of *root*.
        """
        full = resolve_inside(root, path)
        kind = _KIND_BY_SUFFIX.get(full.suffix.lower(), FileKind.TEXT)
        stat = full.stat()
        text = None
        if kind in (FileKind.MARKDOWN, FileKind.TEXT):
            try:
                # A file over 2 MB is never put into a page.
                text = full.read_bytes().decode() if stat.st_size <= 2 * 1024 * 1024 else None
            except UnicodeDecodeError:
                text = None
            if text is None:
                kind = FileKind.BINARY
        rel = full.relative_to(root.resolve()).as_posix()
        return File(
            path=rel,
            kind=kind,
            size=stat.st_size,
            modified_at=datetime.fromtimestamp(stat.st_mtime, UTC),
            deletable=_is_deletable(rel),
            text=text,
        )


def resolve_inside(root: Path, path: str) -> Path:
    """Where the file *path* of the project folder *root* is on the disk, with every `..` and symlink resolved.

    NotFoundError when nothing is there, it is a folder, it is in a `.git` folder, or it is outside *root*.
    """
    if "\0" in path:  # no file has such a name, and `resolve` raises on it
        raise NotFoundError(f"file {path!r} not found")
    root = root.resolve()
    full = (root / path).resolve()
    # In lowercase: macOS finds `.git` under the name `.GIT` too.
    parts = [part.lower() for part in full.relative_to(root).parts] if full.is_relative_to(root) else None
    if parts is None or ".git" in parts or not full.is_file():
        raise NotFoundError(f"file {path} not found")
    return full


def make_aiwe_dir(root: Path) -> Path:
    """`.aiwe` of the project folder *root*, made when missing, with the two files that say who looks into it.

    FileNotFoundError when *root* is gone: a project whose folder is gone must not come back as a new folder.
    """
    folder = root / ".aiwe"
    folder.mkdir(exist_ok=True)
    # git ignores all of it. Inside `.aiwe`, not a line in the `.gitignore` of the project: that file is the project's,
    # and may lose the line. Written only when missing: a file that is written again is empty for a moment, and a
    # commit at that moment would take all of `.aiwe` into the history.
    git_ignore = folder / ".gitignore"
    if not git_ignore.exists():
        git_ignore.write_text("*\n")
    # ripgrep, and the search tool of the Claude CLI built on it, skip what git ignores, even in a folder they are
    # given by name. `.ignore` is read by them and not by git: it lets them search the chats.
    search_ignore = folder / ".ignore"
    if not search_ignore.exists():
        search_ignore.write_text("!/chats/\n!/chats/**\n")
    return folder


def save_upload(root: Path, name: str, source: Path) -> str:
    """Put the file *source* into the uploads of the project folder *root* as a new file, and return its path from that folder.

    *source* may stay where it is: its folder is the caller's to delete. The new file has the last part of *name*. When
    that name is taken, `-2`, `-3` and so on come before its suffix: a file there is never overwritten, since it may be
    the user's only copy. InvalidOperationError for a *name* with no file name in it, or with a control character, and when
    the disk is full.
    """
    base = name.replace("\\", "/").rsplit("/", 1)[-1]  # a browser may send a whole Windows path
    # An agent gets the path as one line of text, so a line break in it could pass for the next line.
    if base in ("", ".", "..") or any(char < " " for char in base):
        raise InvalidOperationError(f"{name!r} is not a file name")
    make_aiwe_dir(root)
    folder = root / UPLOADS_DIR
    folder.mkdir(exist_ok=True)
    stem, suffix = Path(base).stem, Path(base).suffix
    n = 1
    while True:
        target = folder / (base if n == 1 else f"{stem}-{n}{suffix}")
        try:
            _link_or_copy(source, target)
        except FileExistsError:
            n += 1
            continue
        return target.relative_to(root).as_posix()


@contextmanager
def uploads_dropped_on_error(root: Path, paths: list[str]) -> Iterator[None]:
    """Delete the uploads *paths* of the project folder *root* when the block raises; the block may add paths to the list.

    For a block that stores what names these files: refused, it leaves none of them.
    """
    try:
        yield
    except BaseException:
        for path in paths:
            (root / path).unlink(missing_ok=True)
        raise


def delete_file(root: Path, path: str) -> None:
    """Delete the file *path* of the project folder *root* from the disk, as a user asked.

    A path that is a symlink deletes the file it leads to. NotFoundError as `resolve_inside`; InvalidOperationError for
    a file a user may not delete: `File.deletable` says which.
    """
    full = resolve_inside(root, path)
    if not _is_deletable(full.relative_to(root.resolve()).as_posix()):
        raise InvalidOperationError(f"{path} cannot be deleted")
    full.unlink()


def _link_or_copy(source: Path, target: Path) -> None:
    """Make *target* a file with the content of *source*; FileExistsError when it is there already.

    A link takes no time, whatever the size, and unlike a rename it never overwrites. The content is copied where no
    link can be made: the two are on different disks, or the disk knows no links. InvalidOperationError when a copy
    fills the disk; a copy that fails leaves no *target*.
    """
    try:
        target.hardlink_to(source)
    except FileExistsError:
        raise
    except OSError:
        target.touch(exist_ok=False)  # takes the name first: two files of one name never share a file
        try:
            shutil.copyfile(source, target)
        except OSError as e:
            target.unlink()
            if e.errno == errno.ENOSPC:
                raise InvalidOperationError("the disk of the server is full") from e
            raise


def _is_deletable(path: str) -> bool:
    """Whether a user may delete the file *path*, given from the project folder with every `..` and symlink resolved.

    A file the main view of a tree shows, but `README.md`, `RULES.md` and `SERVER-RULES.md`: a file of the project, an
    upload or a draft. The rest is the app's or the agents'.
    """
    # Without regard to case: macOS finds `README.md` under the name `readme.md` too.
    if path.casefold() in ("readme.md", "rules.md", "server-rules.md", "agents.md"):
        return False
    for folder in (Special.UPLOADS, Special.DRAFTS):
        if path.startswith(f"{folder}/"):
            path = path.removeprefix(f"{folder}/")
            break
    return not any(part.startswith(".") for part in path.split("/"))


def _is_empty_folder(path: Path) -> bool:
    """Whether *path* is a folder that holds nothing but names that start with a dot: the main view shows no such folder.

    A symlinked folder is never empty here: it may lead out of the project, so it is not read.
    """
    return path.is_dir() and not path.is_symlink() and all(entry.name.startswith(".") for entry in path.iterdir())


# A file with any other suffix is TEXT.
_KIND_BY_SUFFIX = {
    ".md": FileKind.MARKDOWN,
    ".png": FileKind.IMAGE,
    ".jpg": FileKind.IMAGE,
    ".jpeg": FileKind.IMAGE,
    ".gif": FileKind.IMAGE,
    ".webp": FileKind.IMAGE,
    ".svg": FileKind.IMAGE,
    ".pdf": FileKind.PDF,
    **dict.fromkeys(SOUND_TYPES, FileKind.SOUND),
}
