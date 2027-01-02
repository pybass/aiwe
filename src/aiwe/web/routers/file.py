"""The file pages: the page that shows one file of a project, the bytes of that file, the tree of files, the menu of a file."""

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from aiwe.core.api import Api
from aiwe.core.features.file.folder import SOUND_TYPES
from aiwe.web.project_frame import project_frame, refresh_panes, shows_all_files
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:
    """The router of the file pages; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter(prefix="/projects/{project_dirname}")

    @router.get("/files/{path:path}", response_class=HTMLResponse)
    def file_page(request: Request, project_dirname: str, path: str) -> HTMLResponse:
        """One file of a project, shown by its kind."""
        file = api.get_file(request.state.user, project_dirname, path)
        context = {**project_frame(api, request, project_dirname, file.path), "file": file}
        return templates.TemplateResponse(request, "file/file.html", context)

    @router.get("/tree", response_class=HTMLResponse)
    def file_tree(request: Request, project_dirname: str, path: str = "") -> HTMLResponse:
        """The tree of the project's files as its pages show it, with the entries of the folders named by `open` alone.

        *path* is the file the asking page shows, marked in the tree. The tree is the main view, or all files when
        the browser asked for them.
        """
        current_user = request.state.user
        open_paths = request.query_params.getlist("open")
        context = {
            "project": api.get_project(current_user, project_dirname),
            "files": api.list_files(current_user, project_dirname, open_paths, shows_all_files(request)),
            "open_paths": open_paths,
            "current_path": path,
        }
        return templates.TemplateResponse(request, "project/tree.html", context)

    @router.get("/raw/{path:path}")
    def file_raw(request: Request, project_dirname: str, path: str) -> FileResponse:
        """The bytes of one file: for an image, a PDF, a sound, or a download. The media type comes from the file name."""
        file_path = api.get_file_path(request.state.user, project_dirname, path)
        # A file opened by itself must run no script: a tricked agent may write an `.html` or `.svg` that acts in the
        # app as the user. Without `no-cache` a browser guesses how long the file stays fresh, and may show an old
        # copy of a file an agent has changed.
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"}
        # A browser shows no PDF in a sandbox, and the scripts of a PDF stay in its viewer.
        if file_path.suffix.lower() != ".pdf":
            headers["Content-Security-Policy"] = "sandbox"
        return FileResponse(file_path, headers=headers, media_type=SOUND_TYPES.get(file_path.suffix.lower()))

    @router.get("/menu/{path:path}", response_class=HTMLResponse)
    def file_menu(request: Request, project_dirname: str, path: str, shown: bool = False) -> HTMLResponse:
        """The menu of one file, which its row in the tree fetches when the user opens it.

        `shown` says the asking page shows this file: its menu then deletes it with a plain form.
        """
        current_user = request.state.user
        context = {
            "project": api.get_project(current_user, project_dirname),
            "role": api.get_project_role(current_user, project_dirname),
            "file": api.get_file(current_user, project_dirname, path),
            "shown": shown,
        }
        return templates.TemplateResponse(request, "file/menu.html", context)

    @router.post("/delete/{path:path}")
    def file_delete(request: Request, project_dirname: str, path: str) -> Response:
        """Delete a file, from its menu in the tree.

        The menu of the file the page shows posts a plain form: the page of the project opens in place of the file.
        The menu of any other file posts by htmx: the page stays and fetches the tree again.
        """
        api.delete_file(request.state.user, project_dirname, path)
        if "HX-Request" in request.headers:
            return Response(headers=refresh_panes("files"))
        return RedirectResponse(f"/projects/{project_dirname}", status_code=303)

    return router
