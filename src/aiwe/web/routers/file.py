"""The file pages: the page that shows one file of a project, the bytes of that file, and the tree of the files."""

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import FileResponse, HTMLResponse

from aiwe.core.api import Api
from aiwe.web.project_frame import project_frame, shows_all_files
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:
    """The router of the file pages; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter(prefix="/projects/{project_slug}")

    @router.get("/files/{path:path}", response_class=HTMLResponse)
    def file_page(request: Request, project_slug: str, path: str) -> HTMLResponse:
        """One file of a project, shown by its kind."""
        file = api.get_file(request.state.user, project_slug, path)
        context = {**project_frame(api, request, project_slug, file.path), "file": file}
        return templates.TemplateResponse(request, "file/file.html", context)

    @router.get("/tree", response_class=HTMLResponse)
    def file_tree(request: Request, project_slug: str, path: str = "") -> HTMLResponse:
        """The tree of the project's files as its pages show it, with the entries of the folders named by `open` alone.

        *path* is the file the asking page shows, marked in the tree. The tree is the main view, or all files when
        the browser asked for them.
        """
        current_user = request.state.user
        open_paths = request.query_params.getlist("open")
        context = {
            "project": api.get_project(current_user, project_slug),
            "files": api.list_files(current_user, project_slug, open_paths, shows_all_files(request)),
            "open_paths": open_paths,
            "current_path": path,
        }
        return templates.TemplateResponse(request, "project/tree.html", context)

    @router.get("/raw/{path:path}")
    def file_raw(request: Request, project_slug: str, path: str) -> FileResponse:
        """The bytes of one file: for an image, a PDF, or a download. The media type comes from the file name."""
        file_path = api.get_file_path(request.state.user, project_slug, path)
        # A file opened by itself must run no script: a tricked agent may write an `.html` or `.svg` that acts in the
        # app as the user. Without `no-cache` a browser guesses how long the file stays fresh, and may show an old
        # copy of a file an agent has changed.
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"}
        # A browser shows no PDF in a sandbox, and the scripts of a PDF stay in its viewer.
        if file_path.suffix.lower() != ".pdf":
            headers["Content-Security-Policy"] = "sandbox"
        return FileResponse(file_path, headers=headers)

    return router
