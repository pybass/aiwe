"""What every page inside a project shows around its own content, and how a route has it shown anew."""

import json
from pathlib import PurePosixPath

from aiwe.core.api import Api
from aiwe.core.db.models import User


def project_frame(api: Api, current_user: User, project_slug: str, path: str = "") -> dict[str, object]:
    """The context `project/base.html` needs: the project, the user's level in it, the tree of its files, and its chats.

    The chats come with their marks. *path* is the file the page shows. The tree starts with the folders on the way to
    it open, and every other closed.
    """
    open_paths = [parent.as_posix() for parent in PurePosixPath(path).parents][:-1]  # the last one is the project folder
    return {
        "project": api.get_project(current_user, project_slug),
        "access": api.get_project_access(current_user, project_slug),
        "files": api.list_files(current_user, project_slug, open_paths),
        "open_paths": open_paths,
        "chats": api.list_chats(current_user, project_slug),
        "marks": api.list_chat_marks(current_user, project_slug),
    }


def refresh_panes(*panes: str) -> dict[str, str]:
    """The headers of an answer to a fetch by htmx that changed what *panes* of the page show: `files`, `chats`.

    htmx then fires the event named as the pane on that pane in `project/base.html`, and the pane fetches itself
    again. No headers for no pane.
    """
    return {"HX-Trigger": json.dumps({pane: {"target": f"#{pane}"} for pane in panes})} if panes else {}
