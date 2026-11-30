"""The chats of a project around its pages: the button that creates one, their list in the chats pane, a title, the trash."""

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from aiwe.core.api import Api
from aiwe.web.form import Form
from aiwe.web.project_frame import refresh_panes
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:
    """The router of the list of chats; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter()

    @router.post("/projects/{project_slug}/chats")
    def chat_create(request: Request, project_slug: str) -> RedirectResponse:
        """Create a chat with no title and open it."""
        chat = api.create_chat(request.state.user, project_slug)
        return RedirectResponse(f"/chats/{chat.id}", status_code=303)

    @router.get("/projects/{project_slug}/chats", response_class=HTMLResponse)
    def chat_list(request: Request, project_slug: str, current: int | None = None) -> HTMLResponse:
        """The chats of a project as the chats pane lists them, each with its mark.

        The pane fetches them when a title or a mark may have changed, and every second while an agent works in the
        project. `current` is the id of the chat the page shows: the list sets it apart.
        """
        current_user = request.state.user
        context = {
            "project": api.get_project(current_user, project_slug),
            "chats": api.list_chats(current_user, project_slug),
            "marks": api.list_chat_marks(current_user, project_slug),
            "access": api.get_project_access(current_user, project_slug),
            "current_chat_id": current,
        }
        return templates.TemplateResponse(request, "project/chats.html", context)

    @router.get("/chats/{chat_id}/title", response_class=HTMLResponse)
    def chat_title(request: Request, chat_id: int) -> HTMLResponse:
        """The title of a chat for the header and the tab of its page, which fetches it when a title has changed."""
        context = {"chat": api.get_chat(request.state.user, chat_id)}
        return templates.TemplateResponse(request, "chat/title.html", context)

    @router.post("/chats/{chat_id}/title")
    def chat_rename(request: Request, chat_id: int, form: Form) -> Response:
        """Rename a chat from its menu in the chats pane; the page then fetches the titles it shows."""
        api.rename_chat(request.state.user, chat_id, form.get("title", ""))
        return Response(headers=refresh_panes("chats"))

    @router.post("/chats/{chat_id}/trash")
    def chat_trash(request: Request, chat_id: int) -> Response:
        """Put a chat in the trash, from its menu in the chats pane.

        The menu of the chat the page shows posts a plain form: the page of its project opens in place of the chat.
        The menu of any other chat posts by htmx: the page stays and fetches the list of chats again.
        """
        current_user = request.state.user
        api.trash_chat(current_user, chat_id)
        if "HX-Request" in request.headers:
            return Response(headers=refresh_panes("chats"))
        return RedirectResponse(f"/projects/{api.get_chat(current_user, chat_id).project_slug}", status_code=303)

    @router.post("/chats/{chat_id}/restore")
    def chat_restore(request: Request, chat_id: int) -> Response:
        """Take a chat out of the trash, from its menu in the chats pane or from its own page.

        The page of the chat posts a plain form and is shown anew, with the form that sends a message. The menu of a
        chat the page does not show posts by htmx: the page stays and fetches the list of chats again.
        """
        api.restore_chat(request.state.user, chat_id)
        if "HX-Request" in request.headers:
            return Response(headers=refresh_panes("chats"))
        return RedirectResponse(f"/chats/{chat_id}", status_code=303)

    return router
